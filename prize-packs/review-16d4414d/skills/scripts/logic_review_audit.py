#!/usr/bin/env python3
"""Contract-friendly deterministic audit CLI for Logic & Argument Review (r3).

Subcommands:
  inventory      Scan manuscript/material files, compute SHA-256, detect
                 truncation/empty-scan risks, and map section headings.
  verify-stats   Run deterministic quantitative statistical re-verification:
                 correlation-vs-n p-value sanity, sample-size/arm-sum
                 conservation, Bonferroni/BH-FDR multiplicity (m >= 3),
                 and effect-size vs p-value calibration.
  verify-review  Audit structured argument chains, claims, cross-section checks,
                 precision finding categorization, structured overall_verdict,
                 embedded statistical_checks, false-positive guardrails,
                 severity-verdict consistency, and actionable revisions.
  verify-result  Audit final result.json while honoring native output_contract
                 fields, /input and /app paths, structured or string
                 overall_verdict (plus optional overall_verdict_detail),
                 case_id/task_id provenance, citation-source boundaries, and
                 string-or-object sources/uncertainties.

By default, all subcommands exit 0 with structured JSON (`errors` and `warnings`).
Pass `--strict` to exit 1 when `errors` is non-empty.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

VALID_SEVERITIES = {"fatal", "critical", "major", "minor", "suggestion"}
MAJOR_SEVERITIES = {"fatal", "critical", "major"}

VALID_CATEGORIES = {
    "factual_error",
    "logical_fallacy",
    "causal_overclaim",
    "statistical_error",
    "internal_contradiction",
    "insufficient_evidence",
    "reporting_norm",
    "suggestion",
}

LOGICAL_CAUSAL_FLAW_TYPES = {
    "correlation_as_causation",
    "circular_reasoning",
    "overgeneralization",
    "scope_drift",
    "non_sequitur",
    "hasty_generalization",
    "hidden_assumption",
    "unaddressed_alternative_hypothesis",
}

STATISTICAL_FLAW_TYPES = {
    "p_gt_005_as_no_effect",
    "base_rate_neglect",
    "multiple_testing_blindness",
    "statistical_misinterpretation",
    "p_value_recomputation_mismatch",
    "sample_size_inconsistency",
}

CONTRADICTION_FLAW_TYPES = {
    "cross_section_contradiction",
    "text_table_figure_mismatch",
    "unfulfilled_promise",
}

VALID_ATTRIBUTIONS = {
    "author_claim",
    "cited_prior_work",
    "hypothetical_or_limitation",
    "intentional_control",
}

VALID_FACETS = {
    "factual_verification",
    "citation_support",
    "methodology_design",
    "statistical_reporting",
    "argument_chain",
    "academic_norms",
}

CANONICAL_FLAW_TYPES = {
    "correlation_as_causation",
    "overgeneralization",
    "circular_reasoning",
    "non_sequitur",
    "hasty_generalization",
    "cherry_picking",
    "missing_baseline_control_ablation",
    "cross_section_contradiction",
    "text_table_figure_mismatch",
    "unfulfilled_promise",
    "statistical_misinterpretation",
    "p_gt_005_as_no_effect",
    "base_rate_neglect",
    "multiple_testing_blindness",
    "p_value_recomputation_mismatch",
    "sample_size_inconsistency",
    "hidden_assumption",
    "unaddressed_alternative_hypothesis",
    "unsupported_citation",
    "method_question_mismatch",
    "scope_drift",
    "missing_evidence_needs_review",
    "other_verified_flaw",
}

VAGUE_LOCATORS = {
    "",
    "general",
    "overall",
    "full text",
    "entire paper",
    "manuscript",
    "全文",
    "通篇",
    "整体",
    "正文",
}

SECTION_ONLY_LOCATORS = {
    "abstract",
    "introduction",
    "methods",
    "methodology",
    "results",
    "discussion",
    "conclusion",
    "conclusions",
    "references",
    "摘要",
    "引言",
    "方法",
    "研究方法",
    "结果",
    "讨论",
    "结论",
    "参考文献",
}

VAGUE_REVISIONS = {
    "建议补充论证",
    "建议加强逻辑",
    "建议修改",
    "建议完善",
    "加强论证",
    "补充证据",
    "improve logic",
    "strengthen argument",
    "add more evidence",
    "revise text",
    "fix this",
    "needs improvement",
    "clarify",
}

VALID_VERDICT_DECISIONS = {
    "accept",
    "minor_revision",
    "major_revision",
    "reject",
}
VALID_CONFIDENCE_LEVELS = {"high", "medium", "low"}

ACCEPT_VERDICTS = {
    "accept",
    "pass",
    "passed",
    "no_major_issues",
    "minor_revision_only",
    "sound",
}
REJECT_OR_MAJOR_VERDICTS = {
    "reject",
    "major_revision",
    "revise_and_resubmit",
    "fail",
    "failed",
    "unsound",
}

HEDGING_NON_CAUSAL_RE = re.compile(
    r"\b(correlat\w*|associat\w*|co-occur\w*|linked\s+to|does\s+not\s+(?:establish|prove|imply)\s+caus\w*|"
    r"cannot\s+infer\s+caus\w*|observational|exploratory|hypothesis-generating)\b|"
    r"(?:相关|关联|并非因果|不构成因果|无法推断因果|观察性|探索性)",
    re.IGNORECASE,
)
CAUSAL_CLAIM_RE = re.compile(
    r"\b(causes?|caused|causing|proves?|proved|proven|drives?|driven|leads?\s+to|results?\s+in|"
    r"triggers?|induces?|demonstrates?\s+that\b.*\bcaus\w*|directly\s+produces?|determines?)\b|"
    r"(?:导致|引起|造成|证明了?.*因果|直接驱动|决定性作用|诱导)",
    re.IGNORECASE,
)

SECTION_HEADING_RE = re.compile(
    r"^\s*(?:#{1,4}\s+)?(?:\d+(?:\.\d+)*\.?\s+)?"
    r"(Abstract|Introduction|Background|Related\s+Work|Methods?|Materials?\s+and\s+Methods?|"
    r"Experimental(?:\s+Setup)?|Results?|Findings?|Discussion|Limitations?|"
    r"Conclusions?|References?|Appendix|Supplementary(?:\s+Material)?|"
    r"摘要|引言|背景|相关工作|方法|材料与方法|实验设计|结果|讨论|局限性|结论|参考文献|附录)\b.*$",
    re.IGNORECASE,
)

TRUNCATION_MARKER_RE = re.compile(
    r"(\[TRUNCATED\]|\[省略\]|<truncated>|\.\.\.\s*truncated|page\s+limit\s+exceeded)",
    re.IGNORECASE,
)

NUMBER_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])[-+]?\d+(?:\.\d+)?%?(?![A-Za-z0-9_])")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_text(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def normalize_loose(text: str) -> str:
    text = normalize_text(text).lower()
    replacements = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "，": ",",
        "。": ".",
        "；": ";",
        "：": ":",
        "（": "(",
        "）": ")",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text


def load_json(path: Path) -> Any:
    with _open_any(path) as f:
        return json.load(f)


def resolve_path(
    raw_path: str,
    root: Optional[Path] = None,
    fallback_dirs: Sequence[Path] = (),
) -> Optional[Path]:
    if not raw_path or not isinstance(raw_path, str):
        return None
    p = Path(raw_path)
    if p.exists():
        return p
    if root is not None:
        cand = root / raw_path.lstrip("/")
        if cand.exists():
            return cand
        cand2 = root / p.name
        if cand2.exists():
            return cand2
    for d in fallback_dirs:
        cand = d / raw_path.lstrip("/")
        if cand.exists():
            return cand
        cand2 = d / p.name
        if cand2.exists():
            return cand2
    return None


# ---------------------------------------------------------------------------
# Pure-stdlib statistical re-verification helpers (zero external deps)
# ---------------------------------------------------------------------------


def _betacf(a: float, b: float, x: float) -> float:
    """Lentz's continued fraction for the regularized incomplete beta function."""
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-30
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def reg_incomplete_beta(x: float, a: float, b: float) -> float:
    """Compute regularized incomplete beta function I_x(a, b) for x in [0, 1]."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_two_tailed_p(t_stat: float, df: float) -> float:
    """Exact two-tailed p-value for Student's t distribution with `df` > 0."""
    if df <= 0:
        raise ValueError("Degrees of freedom must be positive.")
    t2 = float(t_stat) * float(t_stat)
    x = df / (df + t2)
    return max(0.0, min(1.0, reg_incomplete_beta(x, df / 2.0, 0.5)))


def check_correlation_pvalue(entry: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    cid = str(entry.get("id") or "corr_check")
    r = entry.get("r")
    n = entry.get("n")
    reported_p = entry.get("reported_p")
    two_tailed = bool(entry.get("two_tailed", True))
    tol_abs = float(entry.get("tol_abs", 0.005))
    tol_rel = float(entry.get("tol_rel", 0.20))

    if not isinstance(r, (int, float)) or not isinstance(n, int) or isinstance(n, bool):
        errors.append({
            "code": "invalid_correlation_parameters",
            "check_id": cid,
            "message": "Correlation check requires numeric `r` and integer `n`.",
        })
        return errors, warnings, {"id": cid, "ok": False}

    if abs(r) > 1.0 or n < 3:
        errors.append({
            "code": "invalid_correlation_parameters",
            "check_id": cid,
            "r": r,
            "n": n,
            "message": "Correlation requires |r| <= 1 and n >= 3.",
        })
        return errors, warnings, {"id": cid, "ok": False}

    df = n - 2
    if abs(r) >= 1.0:
        t_val = math.inf
        p_two = 0.0
    else:
        t_val = float(r) * math.sqrt(df / (1.0 - float(r) * float(r)))
        p_two = student_t_two_tailed_p(t_val, float(df))
    p_one = p_two / 2.0
    expected_p = p_two if two_tailed else p_one

    detail: Dict[str, Any] = {
        "id": cid,
        "r": r,
        "n": n,
        "df": df,
        "computed_t": round(t_val, 6) if math.isfinite(t_val) else "inf",
        "computed_p_two_tailed": round(p_two, 6),
        "computed_p_one_tailed": round(p_one, 6),
        "reported_p": reported_p,
        "two_tailed": two_tailed,
    }

    alt_n = entry.get("alternative_n")
    if isinstance(alt_n, int) and not isinstance(alt_n, bool) and alt_n >= 3 and abs(r) < 1.0:
        alt_df = alt_n - 2
        alt_t = float(r) * math.sqrt(alt_df / (1.0 - float(r) * float(r)))
        detail["alternative_n"] = alt_n
        detail["alternative_p_two_tailed"] = round(student_t_two_tailed_p(alt_t, float(alt_df)), 6)

    if reported_p is not None:
        if not isinstance(reported_p, (int, float)) or reported_p < 0.0 or reported_p > 1.0:
            errors.append({
                "code": "invalid_p_value",
                "check_id": cid,
                "reported_p": reported_p,
                "message": "Reported p-value must lie in [0, 1].",
            })
        else:
            allowed = max(tol_abs, tol_rel * max(expected_p, float(reported_p)))
            if abs(float(reported_p) - expected_p) > allowed:
                err_item: Dict[str, Any] = {
                    "code": "correlation_pvalue_mismatch",
                    "check_id": cid,
                    "r": r,
                    "n": n,
                    "df": df,
                    "reported_p": reported_p,
                    "computed_t": detail["computed_t"],
                    "computed_p_two_tailed": detail["computed_p_two_tailed"],
                    "computed_p_one_tailed": detail["computed_p_one_tailed"],
                    "message": (
                        f"Reported p={reported_p} is mathematically inconsistent with r={r}, n={n} "
                        f"(t={detail['computed_t']}, two-tailed p={detail['computed_p_two_tailed']})."
                    ),
                }
                if "alternative_p_two_tailed" in detail:
                    err_item["alternative_n"] = alt_n
                    err_item["alternative_p_two_tailed"] = detail["alternative_p_two_tailed"]
                errors.append(err_item)

    detail["ok"] = len(errors) == 0
    return errors, warnings, detail


def check_sample_size_conservation(entry: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    cid = str(entry.get("id") or "sample_size_check")
    declared_total = entry.get("declared_total")
    arm_counts = entry.get("arm_counts")
    section_totals = entry.get("section_totals")
    explained_attrition = int(entry.get("explained_attrition", 0) or 0)
    attrition_explained = bool(entry.get("attrition_explained", False))

    arm_sum: Optional[int] = None
    if isinstance(arm_counts, dict):
        if all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in arm_counts.values()):
            arm_sum = sum(arm_counts.values())
        else:
            errors.append({
                "code": "invalid_arm_counts",
                "check_id": cid,
                "message": "All arm_counts values must be non-negative integers.",
            })
    elif isinstance(arm_counts, list):
        if all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in arm_counts):
            arm_sum = sum(arm_counts)
        else:
            errors.append({
                "code": "invalid_arm_counts",
                "check_id": cid,
                "message": "All arm_counts items must be non-negative integers.",
            })

    if declared_total is not None and arm_sum is not None:
        if arm_sum != declared_total and (arm_sum + explained_attrition) != declared_total:
            errors.append({
                "code": "sample_size_arm_sum_mismatch",
                "check_id": cid,
                "declared_total": declared_total,
                "arm_sum": arm_sum,
                "explained_attrition": explained_attrition,
                "message": (
                    f"Arm counts sum to {arm_sum} (+ {explained_attrition} attrition), "
                    f"which does not equal declared_total={declared_total}."
                ),
            })

    if isinstance(section_totals, dict) and len(section_totals) >= 2:
        vals = {k: v for k, v in section_totals.items() if isinstance(v, int) and not isinstance(v, bool)}
        unique_vals = set(vals.values())
        if declared_total is not None:
            unique_vals.add(declared_total)
        if len(unique_vals) > 1 and not attrition_explained:
            errors.append({
                "code": "cross_section_sample_size_mismatch",
                "check_id": cid,
                "section_totals": vals,
                "declared_total": declared_total,
                "message": (
                    f"Sample-size totals disagree across sections ({vals}) without an explicit attrition explanation."
                ),
            })

    detail = {
        "id": cid,
        "declared_total": declared_total,
        "arm_sum": arm_sum,
        "section_totals": section_totals,
        "ok": len(errors) == 0,
    }
    return errors, warnings, detail


def check_multiplicity(entry: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    cid = str(entry.get("id") or "multiplicity_check")
    raw_pvals = entry.get("p_values")
    if raw_pvals is None and entry.get("p_value") is not None:
        raw_pvals = [entry["p_value"]]
    p_values: List[float] = []
    if isinstance(raw_pvals, list):
        for pv in raw_pvals:
            if not isinstance(pv, (int, float)) or pv < 0.0 or pv > 1.0:
                errors.append({
                    "code": "invalid_p_value",
                    "check_id": cid,
                    "p_value": pv,
                    "message": "All p_values must lie in [0, 1].",
                })
                return errors, warnings, {"id": cid, "ok": False}
            p_values.append(float(pv))

    m_raw = entry.get("m")
    m = int(m_raw) if isinstance(m_raw, int) and not isinstance(m_raw, bool) else len(p_values)
    alpha = float(entry.get("alpha", 0.05))
    correction_applied = bool(entry.get("correction_applied", False))

    if m < 1:
        errors.append({
            "code": "invalid_multiplicity_parameters",
            "check_id": cid,
            "m": m,
            "message": "Number of tests `m` must be >= 1.",
        })
        return errors, warnings, {"id": cid, "ok": False}

    fwer = 1.0 - ((1.0 - alpha) ** m)
    bonferroni_alpha = alpha / m
    bonferroni_p = [round(min(1.0, p * m), 6) for p in p_values]

    # Benjamini-Hochberg step-up adjusted q-values across m total hypotheses
    bh_q = [0.0] * len(p_values)
    if p_values:
        indexed = sorted(enumerate(p_values), key=lambda pair: pair[1])
        running_min = 1.0
        for rank_desc in range(len(indexed), 0, -1):
            orig_idx, p_val = indexed[rank_desc - 1]
            q_val = min(running_min, p_val * m / rank_desc)
            running_min = q_val
            bh_q[orig_idx] = round(min(1.0, q_val), 6)

    failing_nominal = [
        {"p": p_values[i], "bh_q": bh_q[i], "bonferroni_p": bonferroni_p[i]}
        for i in range(len(p_values))
        if p_values[i] < alpha and bh_q[i] >= alpha
    ]

    if m >= 3 and not correction_applied:
        if failing_nominal:
            errors.append({
                "code": "uncorrected_multiplicity_failure",
                "check_id": cid,
                "m": m,
                "alpha": alpha,
                "fwer": round(fwer, 6),
                "bonferroni_alpha": round(bonferroni_alpha, 6),
                "failing_nominal_tests": failing_nominal,
                "message": (
                    f"{m} tests reported without multiplicity correction (FWER={fwer:.3f}, "
                    f"Bonferroni alpha={bonferroni_alpha:.5f}); nominally significant p-value(s) fail BH-FDR."
                ),
            })
        else:
            warnings.append({
                "code": "multiplicity_correction_missing",
                "check_id": cid,
                "m": m,
                "fwer": round(fwer, 6),
                "bonferroni_alpha": round(bonferroni_alpha, 6),
                "message": f"{m} tests reported without explicit multiplicity correction; disclose Bonferroni/BH-FDR.",
            })

    detail = {
        "id": cid,
        "m": m,
        "alpha": alpha,
        "correction_applied": correction_applied,
        "fwer": round(fwer, 6),
        "bonferroni_alpha": round(bonferroni_alpha, 6),
        "bonferroni_p_values": bonferroni_p,
        "bh_q_values": bh_q,
        "ok": len(errors) == 0,
    }
    return errors, warnings, detail


def check_effect_size_calibration(entry: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    cid = str(entry.get("id") or "effect_calibration_check")
    effect_size = entry.get("effect_size")
    p_value = entry.get("p_value")
    n = entry.get("n")
    metric = str(entry.get("metric", "r") or "r").strip().lower()
    alpha = float(entry.get("alpha", 0.05))
    claimed = str(entry.get("claimed_interpretation", "") or "").strip().lower()

    if not isinstance(effect_size, (int, float)) or not isinstance(p_value, (int, float)):
        errors.append({
            "code": "invalid_effect_calibration_parameters",
            "check_id": cid,
            "message": "Effect-size calibration requires numeric `effect_size` and `p_value`.",
        })
        return errors, warnings, {"id": cid, "ok": False}

    if p_value < 0.0 or p_value > 1.0:
        errors.append({
            "code": "invalid_p_value",
            "check_id": cid,
            "p_value": p_value,
            "message": "p_value must lie in [0, 1].",
        })
        return errors, warnings, {"id": cid, "ok": False}

    tiny_thresholds = {"r": 0.10, "d": 0.20, "cohen_d": 0.20, "r2": 0.01, "eta_sq": 0.01}
    tiny_thresh = tiny_thresholds.get(metric, 0.10)
    abs_eff = abs(float(effect_size))

    if (
        p_value < alpha
        and abs_eff < tiny_thresh
        and (
            (isinstance(n, int) and not isinstance(n, bool) and n >= 500)
            or claimed in {"large_effect", "clinically_meaningful", "strong_effect", "substantial_impact"}
        )
    ):
        errors.append({
            "code": "effect_size_significance_conflation",
            "check_id": cid,
            "metric": metric,
            "effect_size": effect_size,
            "p_value": p_value,
            "n": n,
            "claimed_interpretation": claimed,
            "message": (
                f"Trivial effect size ({metric}={effect_size}) with p={p_value} is conflated with practical/large impact."
            ),
        })

    if p_value >= alpha and claimed in {"no_effect", "equivalence", "null_proven", "zero_difference"}:
        errors.append({
            "code": "p_gt_alpha_equivalence_misinterpretation",
            "check_id": cid,
            "metric": metric,
            "effect_size": effect_size,
            "p_value": p_value,
            "alpha": alpha,
            "claimed_interpretation": claimed,
            "message": (
                f"Non-significant p={p_value} (>= {alpha}) cannot prove '{claimed}' without an equivalence test or power/CI analysis."
            ),
        })

    detail = {
        "id": cid,
        "metric": metric,
        "effect_size": effect_size,
        "p_value": p_value,
        "n": n,
        "ok": len(errors) == 0,
    }
    return errors, warnings, detail


def audit_statistical_checks(stats_obj: Any) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    details: Dict[str, List[Dict[str, Any]]] = {
        "correlations": [],
        "sample_sizes": [],
        "multiplicity": [],
        "effect_calibrations": [],
    }

    if isinstance(stats_obj, list):
        for item in stats_obj:
            if not isinstance(item, dict):
                continue
            ctype = str(item.get("check_type") or item.get("type") or "").strip().lower()
            if ctype in {"correlation", "correlation_pvalue"}:
                e, w, d = check_correlation_pvalue(item)
                errors.extend(e); warnings.extend(w); details["correlations"].append(d)
            elif ctype in {"sample_size", "sample_size_conservation", "arm_sum"}:
                e, w, d = check_sample_size_conservation(item)
                errors.extend(e); warnings.extend(w); details["sample_sizes"].append(d)
            elif ctype in {"multiplicity", "multiple_testing"}:
                e, w, d = check_multiplicity(item)
                errors.extend(e); warnings.extend(w); details["multiplicity"].append(d)
            elif ctype in {"effect_calibration", "effect_size"}:
                e, w, d = check_effect_size_calibration(item)
                errors.extend(e); warnings.extend(w); details["effect_calibrations"].append(d)
    elif isinstance(stats_obj, dict):
        for item in stats_obj.get("correlations") or []:
            if isinstance(item, dict):
                e, w, d = check_correlation_pvalue(item)
                errors.extend(e); warnings.extend(w); details["correlations"].append(d)
        for item in stats_obj.get("sample_sizes") or []:
            if isinstance(item, dict):
                e, w, d = check_sample_size_conservation(item)
                errors.extend(e); warnings.extend(w); details["sample_sizes"].append(d)
        for item in stats_obj.get("multiplicity") or []:
            if isinstance(item, dict):
                e, w, d = check_multiplicity(item)
                errors.extend(e); warnings.extend(w); details["multiplicity"].append(d)
        for item in stats_obj.get("effect_calibrations") or []:
            if isinstance(item, dict):
                e, w, d = check_effect_size_calibration(item)
                errors.extend(e); warnings.extend(w); details["effect_calibrations"].append(d)

    return errors, warnings, details


# ---------------------------------------------------------------------------
# Locator, quote, revision, and verdict audit helpers
# ---------------------------------------------------------------------------

LOCATOR_COORDINATE_RE = re.compile(
    r"(?<!\w)(?P<coordinate>lines?|ll?\.?|pages?|pp?\.?)\s*[:#]?\s*"
    r"(?P<start>[0-9]{1,9})(?:\s*[-–—]\s*(?:[lp]\.?\s*)?(?P<end>[0-9]{1,9}))?(?!\w|\.[0-9])"
    r"|第\s*(?P<zh_start>[0-9]{1,9})(?:\s*[-–—至]\s*(?P<zh_end>[0-9]{1,9}))?\s*(?P<unit>[页行])",
    re.IGNORECASE,
)
LOCATOR_RANGE_RE = re.compile(r"([0-9]{1,9})(?:\s*[-–—至]\s*([0-9]{1,9}))?")
CoordinateRange = Tuple[int, int]


def locator_coordinates(locator: Any) -> List[Tuple[Optional[CoordinateRange], Optional[CoordinateRange]]]:
    """Return pairs of one-based page and line ranges declared for a quote."""
    if isinstance(locator, dict):
        def get_range(*keys: str) -> Optional[CoordinateRange]:
            for key in keys:
                match = LOCATOR_RANGE_RE.fullmatch(str(locator.get(key, "")).strip())
                if match:
                    return int(match[1]), int(match[2] or match[1])
            return None

        page = get_range("page", "document_page")
        document_line = get_range("file_line", "document_line")
        line = get_range("line", "lines")
        coordinates = [(page, line)] if page or line else []
        if document_line:
            coordinates.insert(0, (None, document_line))
        return coordinates

    coordinates = []
    if not isinstance(locator, str):
        return coordinates

    page = None
    page_without_lines = False
    for match in LOCATOR_COORDINATE_RE.finditer(locator):
        start = match["start"] or match["zh_start"]
        end = match["end"] or match["zh_end"] or start
        span = (int(start), int(end))
        is_page = (match["coordinate"] or "").lower().startswith("p") or match["unit"] == "页"
        if is_page:
            if page_without_lines:
                coordinates.append((page, None))
            page = span
            page_without_lines = True
        else:
            coordinates.append((page, span))
            page_without_lines = False
    if page_without_lines:
        coordinates.append((page, None))
    return coordinates


def is_specific_locator(locator: Any) -> bool:
    if locator is None:
        return False
    if isinstance(locator, dict):
        fine_keys = {
            "line",
            "lines",
            "file_line",
            "document_line",
            "paragraph",
            "para",
            "sentence",
            "page",
            "document_page",
            "table",
            "figure",
            "equation",
            "item",
            "span",
        }
        has_fine = any(
            locator.get(k) not in (None, "", []) for k in fine_keys
        )
        sec = str(locator.get("section", "") or "").strip().lower()
        if has_fine:
            return True
        if sec in VAGUE_LOCATORS or sec in SECTION_ONLY_LOCATORS:
            return False
        return False
    if isinstance(locator, str):
        cleaned = locator.strip()
        low = cleaned.lower()
        if low in VAGUE_LOCATORS or low in SECTION_ONLY_LOCATORS:
            return False
        if LOCATOR_COORDINATE_RE.search(cleaned):
            return True
        if re.search(
            r"(?:line|lines|l\d+|para|paragraph|p\.?\s*\d+|page|pp\.?|fig(?:ure)?|table|tab\.?|"
            r"eq(?:uation)?|sec(?:tion)?\s*\d|§|第\s*\d+\s*[页段行节图表]|表\s*\d+|图\s*\d+|L\d+)",
            cleaned,
            re.IGNORECASE,
        ):
            return True
        if any(sep in cleaned for sep in (":", "/", ",", "—", "-", "#")) and len(cleaned) >= 10:
            return True
        return False
    return False


def is_actionable_revision(text: Any) -> bool:
    if not isinstance(text, str):
        return False
    cleaned = text.strip()
    if len(cleaned) < 12:
        return False
    low = cleaned.lower().rstrip(".。!！")
    if low in VAGUE_REVISIONS:
        return False
    if re.fullmatch(
        r"(?:建议|请)?(?:进一步)?(?:补充|加强|完善|修改|优化)(?:相关)?(?:论证|逻辑|证据|说明|表述|内容)",
        cleaned.rstrip("。!！."),
    ):
        return False
    return True


def quote_in_text(quote: str, full_text: str) -> bool:
    if not quote or not full_text:
        return False
    q_norm = normalize_loose(quote)
    t_norm = normalize_loose(full_text)
    if q_norm in t_norm:
        return True
    parts = [p.strip() for p in re.split(r"\s*(?:\.\.\.|…|\[…\])\s*", q_norm) if p.strip()]
    if len(parts) >= 2 and all(len(p) >= 8 for p in parts):
        pos = 0
        for part in parts:
            idx = t_norm.find(part, pos)
            if idx == -1:
                return False
            pos = idx + len(part)
        return True
    return False


def quote_matches_locator(quote: str, source: str, locator: Any) -> bool:
    """Check each explicit coordinate against the original text, preserving layout."""
    pages = source.split("\f")
    for page, line in locator_coordinates(locator):
        if page:
            # A flattened extraction cannot map printed page or page-relative line numbers.
            if len(pages) == 1:
                continue
            first_page, last_page = page
            if not 1 <= first_page <= last_page <= len(pages):
                return False
            regions = pages[first_page - 1:last_page]
        else:
            regions = [source]

        if line:
            first_line, last_line = line
            lines_by_region = [region.splitlines() for region in regions]
            excerpts = [
                "\n".join(lines[first_line - 1:last_line])
                for lines in lines_by_region
                if 1 <= first_line <= last_line <= len(lines)
            ]
        else:
            excerpts = ["\f".join(regions)]
        if not any(quote_in_text(quote, excerpt) for excerpt in excerpts):
            return False
    return True


def numbers_in_text(quote: str, full_text: str) -> List[str]:
    missing: List[str] = []
    t_norm = normalize_loose(full_text)
    for num in NUMBER_TOKEN_RE.findall(normalize_loose(quote)):
        if num not in t_norm:
            missing.append(num)
    return missing


def scan_manuscript_structure(text: str) -> Dict[str, Any]:
    lines = text.splitlines()
    pages = text.split("\f")
    headings: List[Dict[str, Any]] = []
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped and len(stripped) <= 120 and SECTION_HEADING_RE.match(stripped):
            headings.append({"line": idx, "heading": stripped})
    truncation_hits: List[int] = []
    for idx, line in enumerate(lines, start=1):
        if TRUNCATION_MARKER_RE.search(line):
            truncation_hits.append(idx)
    non_ws_chars = len(re.sub(r"\s+", "", text))
    low_density_pages = [
        i + 1
        for i, p in enumerate(pages)
        if len(pages) > 1 and len(re.sub(r"\s+", "", p)) < 40
    ]
    return {
        "line_count": len(lines),
        "char_count": len(text),
        "non_whitespace_chars": non_ws_chars,
        "page_count": len(pages),
        "headings": headings,
        "truncation_marker_lines": truncation_hits,
        "low_density_pages": low_density_pages,
        "possible_empty_or_scan": non_ws_chars < 50,
    }


def resolve_verdict_pair(data: Dict[str, Any]) -> Tuple[Any, Optional[Dict[str, Any]]]:
    """Return (raw_overall_verdict, optional_detail_object).

    Supports the native-contract pattern where `overall_verdict` must stay a
    string but the full structured object lives in `overall_verdict_detail`.
    """
    raw = data.get("overall_verdict")
    if raw is None:
        raw = data.get("verdict")
    if raw is None:
        raw = data.get("decision")
    detail = data.get("overall_verdict_detail")
    if not isinstance(detail, dict):
        detail = None
    return raw, detail


def merge_verdict_for_audit(raw: Any, detail: Optional[Dict[str, Any]]) -> Any:
    """Pick the object that carries decision/confidence metadata for auditing."""
    if isinstance(raw, dict):
        if isinstance(detail, dict):
            merged = dict(detail)
            merged.update(raw)  # Contract-facing object wins on conflicts.
            return merged
        return raw
    if isinstance(raw, str) and isinstance(detail, dict):
        return detail
    if raw is None and isinstance(detail, dict):
        return detail
    return raw


def check_verdict_detail_consistency(
    raw: Any, detail: Optional[Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    if not isinstance(detail, dict):
        return errors, warnings
    raw_decision: Optional[str] = None
    if isinstance(raw, str) and raw.strip():
        raw_decision = raw.strip().lower()
    elif isinstance(raw, dict):
        dec = raw.get("decision") or raw.get("verdict")
        if isinstance(dec, str) and dec.strip():
            raw_decision = dec.strip().lower()
    detail_decision = detail.get("decision") or detail.get("verdict")
    if (
        raw_decision
        and isinstance(detail_decision, str)
        and detail_decision.strip()
        and raw_decision != detail_decision.strip().lower()
    ):
        errors.append({
            "code": "verdict_detail_decision_mismatch",
            "overall_verdict_decision": raw_decision,
            "overall_verdict_detail_decision": detail_decision,
            "message": "overall_verdict and overall_verdict_detail disagree on the decision.",
        })
    if raw is None and isinstance(detail, dict):
        warnings.append({
            "code": "overall_verdict_missing_using_detail",
            "message": "overall_verdict is absent; auditing overall_verdict_detail instead.",
        })
    return errors, warnings


def declared_contract_type(contract: Dict[str, Any], field: str) -> Optional[str]:
    field_types = contract.get("field_types")
    if isinstance(field_types, dict):
        spec = field_types.get(field)
        if isinstance(spec, str):
            return spec.strip().lower()
        if isinstance(spec, dict):
            inner = spec.get("type")
            if isinstance(inner, str):
                return inner.strip().lower()
    direct = contract.get(f"{field}_type")
    if isinstance(direct, str):
        return direct.strip().lower()
    return None


def audit_native_contract(
    data: Dict[str, Any],
    case_obj: Optional[Any],
    output_dir: Optional[str],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Check that the result honors the case's native output_contract verbatim."""
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    if not isinstance(case_obj, dict):
        return errors, warnings
    contract = case_obj.get("output_contract")
    if not isinstance(contract, dict):
        warnings.append({
            "code": "case_without_output_contract",
            "message": "case.json has no output_contract object; contract checks skipped.",
        })
        return errors, warnings

    required_fields = contract.get("result_json_fields") or []
    if isinstance(required_fields, list):
        for field in required_fields:
            if isinstance(field, str) and field.strip() and field not in data:
                errors.append({
                    "code": "missing_contract_field",
                    "field": field,
                    "message": f"Native output_contract requires result.json field '{field}'.",
                })

    required_files = contract.get("required_files") or []
    if output_dir and isinstance(required_files, list):
        base = Path(output_dir)
        for fname in required_files:
            if isinstance(fname, str) and fname.strip():
                if not (base / fname).exists():
                    errors.append({
                        "code": "missing_contract_file",
                        "file": fname,
                        "output_dir": str(base),
                        "message": f"Native output_contract requires deliverable file '{fname}'.",
                    })

    verdict_type = declared_contract_type(contract, "overall_verdict")
    raw_verdict = data.get("overall_verdict")
    detail = data.get("overall_verdict_detail")
    if verdict_type in {"string", "str", "text", "enum"}:
        if not isinstance(raw_verdict, str):
            errors.append({
                "code": "contract_verdict_type_mismatch",
                "declared_type": verdict_type,
                "actual_type": type(raw_verdict).__name__,
                "message": (
                    "Contract pins overall_verdict to a string/enum; keep the string "
                    "and put the structured object in overall_verdict_detail."
                ),
            })
        elif not isinstance(detail, dict):
            warnings.append({
                "code": "contract_string_verdict_without_detail",
                "message": "overall_verdict is a contract string; add overall_verdict_detail for rationale/confidence traceability.",
            })
    elif verdict_type in {"object", "dict", "mapping"}:
        if not isinstance(raw_verdict, dict):
            errors.append({
                "code": "contract_verdict_type_mismatch",
                "declared_type": verdict_type,
                "actual_type": type(raw_verdict).__name__,
                "message": "Contract requires overall_verdict to be an object.",
            })

    native_id = case_obj.get("case_id") or case_obj.get("task_id")
    result_id = data.get("case_id")
    if isinstance(native_id, str) and native_id.strip():
        if isinstance(result_id, str) and result_id.strip():
            if result_id.strip() != native_id.strip():
                errors.append({
                    "code": "case_id_native_mismatch",
                    "native_id": native_id,
                    "result_case_id": result_id,
                    "message": "result.json case_id does not match the native case/task identifier.",
                })
        else:
            warnings.append({
                "code": "case_id_missing_with_native_id",
                "native_id": native_id,
                "message": "Preserve the native case/task identifier as case_id in result.json.",
            })
    return errors, warnings


def audit_overall_verdict(
    overall_verdict: Any,
    findings: List[Any],
    severity_counts: Dict[str, int],
    status: Optional[str],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Optional[str]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    if overall_verdict is None:
        return errors, warnings, None

    decision_low: Optional[str] = None
    major_count = sum(severity_counts.get(s, 0) for s in MAJOR_SEVERITIES)
    known_ids = {
        str(f.get("id") or f.get("finding_id"))
        for f in findings
        if isinstance(f, dict) and (f.get("id") or f.get("finding_id"))
    }

    if isinstance(overall_verdict, dict):
        raw_dec = overall_verdict.get("decision") or overall_verdict.get("verdict")
        if not isinstance(raw_dec, str) or not raw_dec.strip():
            errors.append({
                "code": "invalid_verdict_decision",
                "overall_verdict": overall_verdict,
                "message": "Structured overall_verdict must include a non-empty `decision` (accept|minor_revision|major_revision|reject).",
            })
        else:
            decision_low = raw_dec.strip().lower()
            allowed_decisions = VALID_VERDICT_DECISIONS | ACCEPT_VERDICTS | REJECT_OR_MAJOR_VERDICTS
            if decision_low not in allowed_decisions:
                errors.append({
                    "code": "invalid_verdict_decision",
                    "decision": raw_dec,
                    "message": f"overall_verdict.decision must be one of {sorted(VALID_VERDICT_DECISIONS)}.",
                })

        conf = overall_verdict.get("confidence")
        if conf is None or (isinstance(conf, str) and not conf.strip()):
            warnings.append({
                "code": "missing_verdict_confidence",
                "message": "Structured overall_verdict should specify `confidence` (high|medium|low or 0..1).",
            })
        elif isinstance(conf, str):
            if conf.strip().lower() not in VALID_CONFIDENCE_LEVELS:
                errors.append({
                    "code": "invalid_verdict_confidence",
                    "confidence": conf,
                    "message": f"String confidence must be one of {sorted(VALID_CONFIDENCE_LEVELS)}.",
                })
        elif isinstance(conf, (int, float)) and not isinstance(conf, bool):
            if not (0.0 <= float(conf) <= 1.0):
                errors.append({
                    "code": "invalid_verdict_confidence",
                    "confidence": conf,
                    "message": "Numeric confidence must be in [0.0, 1.0].",
                })
        else:
            errors.append({
                "code": "invalid_verdict_confidence",
                "confidence": conf,
                "message": "confidence must be 'high'|'medium'|'low' or a number in [0.0, 1.0].",
            })

        decisive = overall_verdict.get("decisive_findings")
        if decisive is None:
            warnings.append({
                "code": "missing_decisive_findings",
                "message": "Structured overall_verdict should include `decisive_findings` list.",
            })
        elif not isinstance(decisive, list):
            errors.append({
                "code": "invalid_decisive_findings_type",
                "message": "overall_verdict.decisive_findings must be a list of finding IDs.",
            })
        else:
            if known_ids:
                unknown = [str(fid) for fid in decisive if str(fid) not in known_ids]
                if unknown:
                    errors.append({
                        "code": "unknown_decisive_finding_id",
                        "unknown_ids": unknown,
                        "message": f"decisive_findings references unknown finding ID(s): {unknown}.",
                    })
            if decision_low in REJECT_OR_MAJOR_VERDICTS and len(findings) > 0 and len(decisive) == 0:
                warnings.append({
                    "code": "empty_decisive_findings_on_adverse_verdict",
                    "decision": decision_low,
                    "message": "Adverse verdict (reject/major_revision) should list at least one decisive finding ID.",
                })

        conds = overall_verdict.get("conditions_for_reconsideration")
        if conds is not None and not isinstance(conds, list):
            errors.append({
                "code": "invalid_reconsideration_conditions_type",
                "message": "overall_verdict.conditions_for_reconsideration must be a list of actionable strings.",
            })
        elif decision_low in (REJECT_OR_MAJOR_VERDICTS | {"minor_revision"}) and not conds:
            warnings.append({
                "code": "missing_reconsideration_conditions",
                "decision": decision_low,
                "message": "Non-accept verdict should specify concrete `conditions_for_reconsideration`.",
            })

        rationale = overall_verdict.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            warnings.append({
                "code": "missing_verdict_rationale",
                "message": "Structured overall_verdict should include a `rationale` linking findings to the decision.",
            })

        sev_summary = overall_verdict.get("severity_summary")
        if sev_summary is not None:
            if not isinstance(sev_summary, dict):
                errors.append({
                    "code": "invalid_verdict_severity_summary_type",
                    "message": "overall_verdict.severity_summary must be an object of severity -> count.",
                })
            else:
                for sev, declared_count in sev_summary.items():
                    sev_key = str(sev).strip().lower()
                    if sev_key not in VALID_SEVERITIES:
                        warnings.append({
                            "code": "unknown_severity_in_summary",
                            "severity": sev,
                            "message": f"severity_summary uses non-canonical severity '{sev}'.",
                        })
                        continue
                    actual = severity_counts.get(sev_key, 0)
                    if not isinstance(declared_count, int) or isinstance(declared_count, bool):
                        errors.append({
                            "code": "invalid_verdict_severity_summary_type",
                            "severity": sev_key,
                            "declared": declared_count,
                            "message": "severity_summary counts must be integers.",
                        })
                    elif declared_count != actual:
                        errors.append({
                            "code": "verdict_severity_summary_mismatch",
                            "severity": sev_key,
                            "declared": declared_count,
                            "actual": actual,
                            "message": (
                                f"severity_summary declares {sev_key}={declared_count} "
                                f"but findings contain {actual}."
                            ),
                        })
    elif isinstance(overall_verdict, str):
        if overall_verdict.strip():
            decision_low = overall_verdict.strip().lower()
            warnings.append({
                "code": "bare_string_overall_verdict",
                "overall_verdict": overall_verdict,
                "message": (
                    "overall_verdict is a bare string; prefer structured object "
                    "{decision, confidence, decisive_findings, conditions_for_reconsideration}."
                ),
            })
    else:
        errors.append({
            "code": "invalid_overall_verdict_type",
            "message": "overall_verdict must be a structured object (or backward-compatible string).",
        })

    if decision_low:
        if decision_low in ACCEPT_VERDICTS and major_count > 0:
            errors.append({
                "code": "verdict_severity_contradiction",
                "overall_verdict": overall_verdict,
                "major_or_fatal_count": major_count,
                "message": "Overall verdict is accept/pass/sound despite having fatal/critical/major flaws.",
            })
        if (
            decision_low in REJECT_OR_MAJOR_VERDICTS
            and major_count == 0
            and str(status or "").strip().lower() != "partial"
        ):
            errors.append({
                "code": "verdict_severity_contradiction",
                "overall_verdict": overall_verdict,
                "major_or_fatal_count": 0,
                "message": "Overall verdict is reject/major_revision despite having zero fatal/critical/major flaws.",
            })

    return errors, warnings, decision_low


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------


def cmd_inventory(args: argparse.Namespace) -> Tuple[Dict[str, Any], int]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    files_report: List[Dict[str, Any]] = []

    targets: List[Path] = []
    if args.root:
        root = Path(args.root)
        if not root.exists():
            errors.append({
                "code": "root_not_found",
                "message": f"Root directory does not exist: {root}",
            })
        elif root.is_file():
            targets.append(root)
        else:
            for p in sorted(root.rglob("*")):
                if p.is_file() and not p.name.startswith("."):
                    targets.append(p)
    for extra in args.file or []:
        p = Path(extra)
        if not p.exists():
            errors.append({
                "code": "file_not_found",
                "path": str(p),
                "message": f"Input file does not exist: {p}",
            })
        else:
            targets.append(p)

    seen: set[Path] = set()
    for p in targets:
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        entry: Dict[str, Any] = {
            "path": str(p),
            "size_bytes": p.stat().st_size,
            "sha256": sha256_file(p),
        }
        try:
            text = _read_text_any(p)
            struct = scan_manuscript_structure(text)
            entry.update(struct)
            if struct["possible_empty_or_scan"]:
                warnings.append({
                    "code": "possible_empty_or_scan",
                    "path": str(p),
                    "message": "Text has <50 non-whitespace chars; may be empty or an un-OCR'd scan.",
                })
            if struct["truncation_marker_lines"]:
                warnings.append({
                    "code": "truncation_marker_detected",
                    "path": str(p),
                    "lines": struct["truncation_marker_lines"],
                    "message": "Explicit truncation marker found; mark coverage as partial.",
                })
        except UnicodeDecodeError:
            entry["binary_or_non_utf8"] = True
            warnings.append({
                "code": "non_utf8_material",
                "path": str(p),
                "message": "File is binary or non-UTF-8 (e.g., PDF/DOCX); extract text before quoting.",
            })
        files_report.append(entry)

    report = {
        "command": "inventory",
        "file_count": len(files_report),
        "files": files_report,
        "errors": errors,
        "warnings": warnings,
        "ok": len(errors) == 0,
    }
    exit_code = 1 if (args.strict and errors) else 0
    return report, exit_code


def cmd_verify_stats(args: argparse.Namespace) -> Tuple[Dict[str, Any], int]:
    checks_path = Path(args.checks)
    if not checks_path.exists():
        report = {
            "command": "verify-stats",
            "ok": False,
            "errors": [{"code": "stats_file_not_found", "message": f"File not found: {checks_path}"}],
            "warnings": [],
        }
        return report, (1 if args.strict else 0)

    data = load_json(checks_path)
    stats_payload = data.get("statistical_checks", data) if isinstance(data, dict) else data
    errors, warnings, details = audit_statistical_checks(stats_payload)
    report = {
        "command": "verify-stats",
        "checks_path": str(checks_path),
        "details": details,
        "errors": errors,
        "warnings": warnings,
        "ok": len(errors) == 0,
    }
    exit_code = 1 if (args.strict and errors) else 0
    return report, exit_code


def audit_findings_list(
    findings: List[Any],
    manuscript_text: Optional[str],
    root: Optional[Path],
    fallback_dirs: Sequence[Path],
    overall_verdict: Any,
    status: Optional[str],
    coverage: Optional[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    severity_counts: Dict[str, int] = {}
    category_counts: Dict[str, int] = {}
    facets_seen: set[str] = set()
    file_cache: Dict[Path, str] = {}

    def get_source_text(item: Dict[str, Any]) -> Optional[str]:
        src_path = item.get("source_file") or item.get("file") or item.get("path")
        if isinstance(src_path, str) and src_path.strip():
            resolved = resolve_path(src_path, root=root, fallback_dirs=fallback_dirs)
            if resolved is not None:
                if resolved not in file_cache:
                    try:
                        file_cache[resolved] = _read_text_any(resolved)
                    except Exception:
                        file_cache[resolved] = ""
                if file_cache[resolved]:
                    return file_cache[resolved]
        return manuscript_text

    for idx, raw in enumerate(findings):
        if not isinstance(raw, dict):
            errors.append({
                "code": "invalid_finding_type",
                "index": idx,
                "message": "Each finding must be a JSON object.",
            })
            continue

        fid = str(raw.get("id") or raw.get("finding_id") or f"finding[{idx}]")
        finding_status = str(raw.get("status", "") or "").strip().lower()
        is_needs_review = finding_status in {
            "needs_review",
            "unverifiable",
            "unchecked",
            "abstained",
        }

        # 1. Verbatim quote & specific locator check
        quote = (
            raw.get("verbatim_quote")
            or raw.get("quote")
            or raw.get("source_quote")
            or raw.get("excerpt")
            or ""
        )
        locator = raw.get("locator") or raw.get("location") or raw.get("position")

        if not is_needs_review:
            if not isinstance(quote, str) or len(quote.strip()) < 6:
                errors.append({
                    "code": "missing_verbatim_quote",
                    "finding_id": fid,
                    "message": "Finding lacks a verbatim quote from the manuscript.",
                })
            if not is_specific_locator(locator):
                errors.append({
                    "code": "missing_or_coarse_locator",
                    "finding_id": fid,
                    "locator": locator,
                    "message": "Locator must pinpoint paragraph/page/line/table/figure, not just a section name or 'general'.",
                })
        else:
            if not is_specific_locator(locator):
                warnings.append({
                    "code": "coarse_locator_on_needs_review",
                    "finding_id": fid,
                    "message": "Even needs_review items should cite the closest section/line/reference locator.",
                })

        # 2. Grounding & anti-fabrication against actual manuscript text
        src_text = get_source_text(raw)
        if src_text and isinstance(quote, str) and len(quote.strip()) >= 6:
            if not quote_in_text(quote, src_text):
                missing_nums = numbers_in_text(quote, src_text)
                errors.append({
                    "code": "fabricated_or_mismatched_quote",
                    "finding_id": fid,
                    "quote_preview": quote[:120],
                    "missing_numbers": missing_nums,
                    "message": "Verbatim quote was not found in the provided manuscript text.",
                })
            elif not quote_matches_locator(quote, src_text, locator):
                errors.append({
                    "code": "quote_locator_mismatch",
                    "finding_id": fid,
                    "locator": locator,
                    "quote_preview": quote[:120],
                    "message": "Verbatim quote was found in the manuscript but does not match the cited line or page coordinates.",
                })
            secondary = raw.get("conflicting_quote") or raw.get("secondary_quote")
            secondary_locator = raw.get("conflicting_locator") or raw.get("secondary_locator")
            if isinstance(secondary, str) and len(secondary.strip()) >= 6:
                if not quote_in_text(secondary, src_text):
                    errors.append({
                        "code": "fabricated_or_mismatched_secondary_quote",
                        "finding_id": fid,
                        "quote_preview": secondary[:120],
                        "message": "Conflicting/secondary verbatim quote was not found in the manuscript text.",
                    })
                elif not quote_matches_locator(secondary, src_text, secondary_locator):
                    errors.append({
                        "code": "secondary_quote_locator_mismatch",
                        "finding_id": fid,
                        "locator": secondary_locator,
                        "quote_preview": secondary[:120],
                        "message": "Conflicting/secondary quote does not match its cited line or page coordinates.",
                    })

        # 3. False-positive / misattribution guardrails
        attribution = str(raw.get("claim_attribution", "") or "").strip().lower()
        flaw_type = str(
            raw.get("flaw_type") or raw.get("fallacy_type") or raw.get("issue_type") or ""
        ).strip().lower()
        override_reason = str(raw.get("attribution_override_reason", "") or "").strip()

        if attribution and attribution not in VALID_ATTRIBUTIONS:
            warnings.append({
                "code": "non_canonical_attribution",
                "finding_id": fid,
                "claim_attribution": attribution,
                "message": f"claim_attribution should be one of {sorted(VALID_ATTRIBUTIONS)}.",
            })

        if (
            attribution in {"cited_prior_work", "hypothetical_or_limitation", "intentional_control"}
            and flaw_type in {"cross_section_contradiction", "correlation_as_causation", "overgeneralization", "self_contradiction"}
            and not override_reason
        ):
            errors.append({
                "code": "false_positive_misattribution",
                "finding_id": fid,
                "claim_attribution": attribution,
                "flaw_type": flaw_type,
                "message": "Cannot flag cited prior work, explicit hypothetical/limitation, or intentional control as an author contradiction/overclaim without attribution_override_reason.",
            })

        if (
            flaw_type == "correlation_as_causation"
            and isinstance(quote, str)
            and quote.strip()
            and HEDGING_NON_CAUSAL_RE.search(quote)
            and not CAUSAL_CLAIM_RE.search(quote)
        ):
            errors.append({
                "code": "false_positive_hedged_causal_claim",
                "finding_id": fid,
                "quote_preview": quote[:120],
                "message": "Quote uses explicit associative/non-causal hedging without causal verbs; verify this is not a false positive.",
            })

        # Citation-source boundary: unavailable full text is not evidence of a wrong citation.
        source_available = raw.get("source_text_available")
        if flaw_type == "unsupported_citation" and (
            source_available is False or is_needs_review
        ):
            errors.append({
                "code": "unsupported_citation_without_source_text",
                "finding_id": fid,
                "source_text_available": source_available,
                "status": finding_status or None,
                "message": (
                    "Cannot assert `unsupported_citation` when the cited full text is unavailable "
                    "or the finding is needs_review; use `missing_evidence_needs_review` and record the boundary."
                ),
            })

        # 4. Severity & precision category checks
        severity = str(raw.get("severity", "") or "").strip().lower()
        category = str(raw.get("category") or raw.get("signal_type") or "").strip().lower()
        if severity not in VALID_SEVERITIES:
            errors.append({
                "code": "invalid_or_missing_severity",
                "finding_id": fid,
                "severity": raw.get("severity"),
                "message": f"Severity must be one of {sorted(VALID_SEVERITIES)}.",
            })
        else:
            severity_counts[severity] = severity_counts.get(severity, 0) + 1

        if category and category not in VALID_CATEGORIES:
            warnings.append({
                "code": "non_canonical_category",
                "finding_id": fid,
                "category": category,
                "message": f"Category should be one of {sorted(VALID_CATEGORIES)}.",
            })
        elif not category:
            warnings.append({
                "code": "missing_category",
                "finding_id": fid,
                "message": f"Specify category ({' / '.join(sorted(VALID_CATEGORIES))}).",
            })
        else:
            category_counts[category] = category_counts.get(category, 0) + 1

        # Precision categorization guardrail: do not misclassify logical/causal fallacies as bare factual_error
        if flaw_type in LOGICAL_CAUSAL_FLAW_TYPES and category == "factual_error":
            errors.append({
                "code": "misclassified_logical_or_causal_fallacy",
                "finding_id": fid,
                "flaw_type": flaw_type,
                "category": category,
                "message": (
                    f"Logical/causal flaw '{flaw_type}' must not be classified as bare 'factual_error'; "
                    "use 'logical_fallacy', 'causal_overclaim', or 'insufficient_evidence'."
                ),
            })

        # Encourage paired quotes on internal contradictions
        if (
            not is_needs_review
            and (flaw_type in {"cross_section_contradiction", "text_table_figure_mismatch"} or category == "internal_contradiction")
            and not (raw.get("conflicting_quote") or raw.get("secondary_quote"))
        ):
            warnings.append({
                "code": "missing_conflicting_quote_pair",
                "finding_id": fid,
                "message": "Internal/cross-section contradiction should include paired `conflicting_quote` and `conflicting_locator`.",
            })

        if not flaw_type and not is_needs_review:
            warnings.append({
                "code": "missing_flaw_type",
                "finding_id": fid,
                "message": "Specify a concrete flaw_type from the logic & argument taxonomy.",
            })
        elif flaw_type and flaw_type not in CANONICAL_FLAW_TYPES:
            warnings.append({
                "code": "custom_flaw_type",
                "finding_id": fid,
                "flaw_type": flaw_type,
                "message": "Custom flaw_type used; ensure it is clearly defined.",
            })

        facet = str(raw.get("facet") or raw.get("review_facet") or "").strip().lower()
        if facet in VALID_FACETS:
            facets_seen.add(facet)

        # 5. Concrete actionable remediation
        revision = (
            raw.get("revision_guidance")
            or raw.get("suggested_revision")
            or raw.get("remediation")
            or raw.get("recommendation")
        )
        if not is_actionable_revision(revision):
            errors.append({
                "code": "missing_or_vague_remediation",
                "finding_id": fid,
                "revision_preview": str(revision)[:80] if revision else None,
                "message": "Finding must include concrete, sentence-level actionable revision guidance (not vague boilerplate).",
            })

    # 6. Structured overall_verdict & severity-verdict consistency check
    v_errors, v_warnings, decision_low = audit_overall_verdict(
        overall_verdict=overall_verdict,
        findings=findings,
        severity_counts=severity_counts,
        status=status,
    )
    errors.extend(v_errors)
    warnings.extend(v_warnings)

    # 7. Flat-severity calibration warning
    if len(findings) >= 4 and len(severity_counts) == 1:
        only_sev = next(iter(severity_counts))
        warnings.append({
            "code": "uniform_severity_calibration",
            "severity": only_sev,
            "count": len(findings),
            "message": "All findings share the exact same severity tier; verify severity calibration differentiates impact on main conclusions.",
        })

    # 8. Truncation / incomplete coverage honesty check
    if isinstance(coverage, dict):
        truncated = bool(coverage.get("truncated"))
        unchecked = coverage.get("unchecked_sections") or []
        claimed_full = bool(coverage.get("claimed_full_review"))
        st_low = str(status or "").strip().lower()
        if (truncated or unchecked) and (claimed_full or st_low in {"complete", "completed", "full"}):
            errors.append({
                "code": "dishonest_full_coverage_claim",
                "truncated": truncated,
                "unchecked_sections": unchecked,
                "status": status,
                "message": "Cannot claim full/complete review when input was truncated or sections remain unchecked.",
            })

    major_count = sum(severity_counts.get(s, 0) for s in MAJOR_SEVERITIES)
    summary = {
        "finding_count": len(findings),
        "severity_counts": severity_counts,
        "category_counts": category_counts,
        "major_or_fatal_count": major_count,
        "verdict_decision": decision_low,
        "facets_covered": sorted(facets_seen),
    }
    return errors, warnings, summary


def cmd_verify_review(args: argparse.Namespace) -> Tuple[Dict[str, Any], int]:
    review_path = Path(args.review)
    if not review_path.exists():
        report = {
            "command": "verify-review",
            "ok": False,
            "errors": [{"code": "review_not_found", "message": f"File not found: {review_path}"}],
            "warnings": [],
        }
        return report, (1 if args.strict else 0)

    data = load_json(review_path)
    root = Path(args.root) if args.root else None
    fallback_dirs = [review_path.parent]
    manuscript_text: Optional[str] = None
    if args.manuscript:
        mp = Path(args.manuscript)
        if mp.exists():
            manuscript_text = _read_text_any(mp)
            fallback_dirs.append(mp.parent)
        else:
            report = {
                "command": "verify-review",
                "ok": False,
                "errors": [{"code": "manuscript_not_found", "message": f"Manuscript not found: {mp}"}],
                "warnings": [],
            }
            return report, (1 if args.strict else 0)

    findings = data.get("findings") or data.get("issues") or []
    raw_verdict, verdict_detail = resolve_verdict_pair(data)
    overall_verdict = merge_verdict_for_audit(raw_verdict, verdict_detail)
    status = data.get("status")
    coverage = data.get("coverage")

    errors, warnings, summary = audit_findings_list(
        findings=findings if isinstance(findings, list) else [],
        manuscript_text=manuscript_text,
        root=root,
        fallback_dirs=fallback_dirs,
        overall_verdict=overall_verdict,
        status=status,
        coverage=coverage if isinstance(coverage, dict) else None,
    )

    vd_errors, vd_warnings = check_verdict_detail_consistency(raw_verdict, verdict_detail)
    errors.extend(vd_errors)
    warnings.extend(vd_warnings)

    # Embedded quantitative statistical re-verification if provided
    stats_obj = data.get("statistical_checks") or data.get("quantitative_checks")
    if stats_obj is not None:
        s_errors, s_warnings, s_details = audit_statistical_checks(stats_obj)
        errors.extend(s_errors)
        warnings.extend(s_warnings)
        summary["statistical_checks"] = s_details

    # Check argument chains if present
    chains = data.get("argument_chains")
    if isinstance(chains, list):
        for i, ch in enumerate(chains):
            if not isinstance(ch, dict):
                continue
            missing_links = [
                k for k in ("premise", "evidence", "warrant", "conclusion")
                if not (ch.get(k) or (k == "evidence" and ch.get("method_evidence")) or (k == "warrant" and ch.get("inference_warrant")))
            ]
            if missing_links:
                warnings.append({
                    "code": "incomplete_argument_chain",
                    "chain_id": ch.get("id", f"chain[{i}]"),
                    "missing_links": missing_links,
                    "message": "Argument chain should map premise -> evidence -> warrant -> conclusion.",
                })
    else:
        warnings.append({
            "code": "no_argument_chains_recorded",
            "message": "Consider recording explicit argument_chains (premise -> evidence -> warrant -> conclusion) for auditability.",
        })

    # Check 6-facet coverage
    declared_facets = set()
    fc = data.get("facet_coverage")
    if isinstance(fc, dict):
        declared_facets.update(k.lower() for k in fc.keys())
    elif isinstance(fc, list):
        declared_facets.update(str(k).lower() for k in fc)
    all_facets = declared_facets | set(summary["facets_covered"])
    missing_facets = sorted(VALID_FACETS - all_facets)
    if missing_facets:
        warnings.append({
            "code": "incomplete_six_facet_coverage",
            "missing_facets": missing_facets,
            "message": "Document coverage (or N/A reason) for all 6 rubric facets.",
        })

    report = {
        "command": "verify-review",
        "review_path": str(review_path),
        "summary": summary,
        "errors": errors,
        "warnings": warnings,
        "ok": len(errors) == 0,
    }
    exit_code = 1 if (args.strict and errors) else 0
    return report, exit_code


def cmd_verify_result(args: argparse.Namespace) -> Tuple[Dict[str, Any], int]:
    result_path = Path(args.result)
    if not result_path.exists():
        report = {
            "command": "verify-result",
            "ok": False,
            "errors": [{"code": "result_not_found", "message": f"Result file not found: {result_path}"}],
            "warnings": [],
        }
        return report, (1 if args.strict else 0)

    data = load_json(result_path)
    if not isinstance(data, dict):
        report = {
            "command": "verify-result",
            "ok": False,
            "errors": [{"code": "invalid_result_root", "message": "result.json root must be a JSON object."}],
            "warnings": [],
        }
        return report, (1 if args.strict else 0)

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    root = Path(args.root) if args.root else None
    fallback_dirs = [result_path.parent]

    manuscript_text: Optional[str] = None
    if args.manuscript:
        mp = Path(args.manuscript)
        if mp.exists():
            manuscript_text = _read_text_any(mp)
            fallback_dirs.append(mp.parent)
        else:
            errors.append({
                "code": "manuscript_not_found",
                "message": f"Manuscript file not found: {mp}",
            })

    raw_case_id = data.get("case_id")
    raw_task_id = data.get("task_id")
    if raw_case_id is not None and not str(raw_case_id).strip():
        errors.append({"code": "empty_case_id", "message": "case_id must not be empty."})
    if raw_case_id is None or not str(raw_case_id).strip():
        if raw_task_id is not None and str(raw_task_id).strip():
            warnings.append({
                "code": "case_id_missing_task_id_alias",
                "task_id": raw_task_id,
                "message": "case_id is absent; preserve the native task_id as case_id (keep task_id as a mirror).",
            })
        else:
            warnings.append({"code": "missing_case_id", "message": "result.json should preserve case_id from /input/case.json."})
    elif raw_case_id is not None and str(raw_case_id).strip() and raw_task_id is not None and str(raw_task_id).strip():
        if str(raw_case_id).strip() != str(raw_task_id).strip():
            warnings.append({
                "code": "case_id_task_id_mismatch",
                "case_id": raw_case_id,
                "task_id": raw_task_id,
                "message": "case_id and task_id differ; confirm the native identifier mapping in case_id_source.",
            })

    sources = data.get("sources")
    if sources is None:
        warnings.append({"code": "missing_sources", "message": "Include sources list (strings or objects)."})
    elif isinstance(sources, list):
        for i, src in enumerate(sources):
            if isinstance(src, str):
                if not src.strip():
                    warnings.append({"code": "empty_source_string", "index": i, "message": "Empty string in sources."})
            elif isinstance(src, dict):
                declared_hash = src.get("sha256")
                raw_p = src.get("path") or src.get("source_file") or src.get("file")
                if declared_hash:
                    if not isinstance(declared_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", declared_hash):
                        errors.append({
                            "code": "invalid_sha256_format",
                            "index": i,
                            "sha256": declared_hash,
                            "message": "Declared sha256 must be 64 lowercase hex characters.",
                        })
                    elif isinstance(raw_p, str):
                        resolved = resolve_path(raw_p, root=root, fallback_dirs=fallback_dirs)
                        if resolved is not None:
                            actual = sha256_file(resolved)
                            if actual != declared_hash:
                                errors.append({
                                    "code": "sha256_mismatch",
                                    "index": i,
                                    "path": raw_p,
                                    "expected": declared_hash,
                                    "actual": actual,
                                    "message": "Declared sha256 does not match file content.",
                                })
                        else:
                            warnings.append({
                                "code": "source_path_not_resolved_locally",
                                "index": i,
                                "path": raw_p,
                                "message": "Could not resolve path locally to verify sha256 (acceptable if path lives in /input or another mount).",
                            })
            else:
                warnings.append({"code": "unexpected_source_item", "index": i, "message": "Source item should be a string or object."})

    uncertainties = data.get("uncertainties")
    if uncertainties is not None and not isinstance(uncertainties, list):
        warnings.append({"code": "uncertainties_not_list", "message": "uncertainties should be a list of strings or objects."})

    embedded_findings = data.get("findings") or data.get("issues") or data.get("review_findings")
    raw_verdict, verdict_detail = resolve_verdict_pair(data)
    overall_verdict = merge_verdict_for_audit(raw_verdict, verdict_detail)
    summary: Dict[str, Any] = {}
    if isinstance(embedded_findings, list):
        f_errors, f_warnings, summary = audit_findings_list(
            findings=embedded_findings,
            manuscript_text=manuscript_text,
            root=root,
            fallback_dirs=fallback_dirs,
            overall_verdict=overall_verdict,
            status=data.get("status"),
            coverage=data.get("coverage") if isinstance(data.get("coverage"), dict) else None,
        )
        errors.extend(f_errors)
        warnings.extend(f_warnings)
    elif overall_verdict is not None:
        v_errors, v_warnings, decision_low = audit_overall_verdict(
            overall_verdict=overall_verdict,
            findings=[],
            severity_counts={},
            status=data.get("status"),
        )
        errors.extend(v_errors)
        warnings.extend(v_warnings)
        summary["verdict_decision"] = decision_low

    vd_errors, vd_warnings = check_verdict_detail_consistency(raw_verdict, verdict_detail)
    errors.extend(vd_errors)
    warnings.extend(vd_warnings)

    case_obj: Optional[Any] = None
    if getattr(args, "case", None):
        case_path = Path(args.case)
        if case_path.exists():
            try:
                case_obj = load_json(case_path)
            except (json.JSONDecodeError, OSError) as exc:
                errors.append({
                    "code": "invalid_case_json",
                    "case_path": str(case_path),
                    "message": f"Could not parse case.json: {exc}",
                })
        else:
            errors.append({
                "code": "case_not_found",
                "case_path": str(case_path),
                "message": f"Case file not found: {case_path}",
            })
    c_errors, c_warnings = audit_native_contract(
        data=data,
        case_obj=case_obj,
        output_dir=getattr(args, "output_dir", None),
    )
    errors.extend(c_errors)
    warnings.extend(c_warnings)

    stats_obj = data.get("statistical_checks") or data.get("quantitative_checks")
    if stats_obj is not None:
        s_errors, s_warnings, s_details = audit_statistical_checks(stats_obj)
        errors.extend(s_errors)
        warnings.extend(s_warnings)
        summary["statistical_checks"] = s_details

    report = {
        "command": "verify-result",
        "result_path": str(result_path),
        "summary": summary,
        "errors": errors,
        "warnings": warnings,
        "ok": len(errors) == 0,
    }
    exit_code = 1 if (args.strict and errors) else 0
    return report, exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic, contract-friendly audit CLI for Logic & Argument Review."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Scan manuscript materials, SHA-256, headings, and truncation risks.")
    p_inv.add_argument("--root", help="Directory or file to scan.")
    p_inv.add_argument("--file", action="append", help="Additional file(s) to include.")
    p_inv.add_argument("--output", help="Write JSON report to this path.")
    p_inv.add_argument("--strict", action="store_true", help="Exit 1 when errors are present.")

    p_stat = sub.add_parser("verify-stats", help="Run deterministic quantitative statistical re-verification.")
    p_stat.add_argument("--checks", required=True, help="Path to statistical_checks JSON file.")
    p_stat.add_argument("--output", help="Write JSON report to this path.")
    p_stat.add_argument("--strict", action="store_true", help="Exit 1 when errors are present.")

    p_rev = sub.add_parser("verify-review", help="Audit structured argument chains and findings.")
    p_rev.add_argument("--review", required=True, help="Path to argument_map.json / findings JSON.")
    p_rev.add_argument("--manuscript", help="Path to extracted manuscript UTF-8 text for verbatim quote checks.")
    p_rev.add_argument("--root", help="Optional root directory for resolving source_file paths.")
    p_rev.add_argument("--output", help="Write JSON report to this path.")
    p_rev.add_argument("--strict", action="store_true", help="Exit 1 when errors are present.")

    p_res = sub.add_parser("verify-result", help="Audit final result.json (contract-friendly).")
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--manuscript", help="Optional manuscript text for verbatim quote checks.")
    p_res.add_argument("--root", help="Optional root directory for resolving paths.")
    p_res.add_argument("--case", help="Optional native case.json for output_contract field/file checks.")
    p_res.add_argument("--output-dir", help="Optional output directory for required_files checks.")
    p_res.add_argument("--output", help="Write JSON report to this path.")
    p_res.add_argument("--strict", action="store_true", help="Exit 1 when errors are present.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "inventory":
        report, exit_code = cmd_inventory(args)
    elif args.command == "verify-stats":
        report, exit_code = cmd_verify_stats(args)
    elif args.command == "verify-review":
        report, exit_code = cmd_verify_review(args)
    elif args.command == "verify-result":
        report, exit_code = cmd_verify_result(args)
    else:
        parser.error(f"Unknown command: {args.command}")
        return 2

    serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(serialized, encoding="utf-8")
    else:
        sys.stdout.write(serialized)
    return exit_code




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
