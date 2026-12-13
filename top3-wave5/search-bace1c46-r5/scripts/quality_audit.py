#!/usr/bin/env python3
"""
Literature Research Quality Appraisal — Router, GRADE Calculator & Non-Blocking Auditor.
Pure Python 3.9+ stdlib CLI. Exits 0 by default (structured errors/warnings JSON);
pass --strict to exit 1 when hard methodological/fabrication errors are present.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# Study-design -> Framework & Reporting Checklist Routing Tables
# ---------------------------------------------------------------------------

DESIGN_ALIASES: Dict[str, str] = {
    "rct": "rct",
    "randomized_controlled_trial": "rct",
    "randomised_controlled_trial": "rct",
    "randomized_trial": "rct",
    "randomised_trial": "rct",
    "cluster_rct": "rct",
    "crossover_rct": "rct",
    "clinical_trial_randomized": "rct",
    "observational": "observational",
    "cohort": "observational",
    "prospective_cohort": "observational",
    "retrospective_cohort": "observational",
    "case_control": "observational",
    "case-control": "observational",
    "cross_sectional": "observational",
    "cross-sectional": "observational",
    "non_randomized": "observational",
    "quasi_experimental": "observational",
    "ecological": "observational",
    "systematic_review": "systematic_review",
    "meta_analysis": "systematic_review",
    "meta-analysis": "systematic_review",
    "systematic_review_and_meta_analysis": "systematic_review",
    "scoping_review": "systematic_review",
    "umbrella_review": "systematic_review",
    "diagnostic": "diagnostic",
    "diagnostic_accuracy": "diagnostic",
    "diagnostic_test_accuracy": "diagnostic",
    "dta": "diagnostic",
    "animal": "animal",
    "preclinical": "animal",
    "in_vivo": "animal",
    "animal_experiment": "animal",
    "qualitative": "qualitative",
    "mixed_methods": "mixed_methods",
    "mixed-methods": "mixed_methods",
    "computational": "computational",
    "benchmark": "computational",
    "in_vitro": "in_vitro",
    "case_report": "case_report",
    "case_series": "case_report",
}

FRAMEWORK_SPECS: Dict[str, Dict[str, Any]] = {
    "rct": {
        "recommended_frameworks": ["RoB 2", "Cochrane RoB 2", "RoB 1", "Jadad"],
        "allowed_framework_tokens": {"rob2", "rob 2", "cochrane rob 2", "cochrane rob", "rob1", "rob 1", "jadad"},
        "reporting_checklists": ["CONSORT"],
        "required_domains": [
            "randomization_process",
            "deviations_from_intended_interventions",
            "missing_outcome_data",
            "measurement_of_outcome",
            "selection_of_reported_result",
        ],
        "grade_starting_level": "High",
        "aggregation_rule": (
            "RoB 2 overall: any domain 'high' -> High; no 'high' and >=1 'some_concerns' -> "
            "Some concerns; all domains 'low' -> Low; missing key full-text domains -> Unclear."
        ),
    },
    "observational": {
        "recommended_frameworks": ["ROBINS-I", "NOS", "Newcastle-Ottawa Scale", "JBI"],
        "allowed_framework_tokens": {
            "robins-i", "robins i", "robins-e", "robins e", "nos",
            "newcastle-ottawa", "newcastle ottawa", "jbi", "nih", "downs and black",
        },
        "reporting_checklists": ["STROBE"],
        "required_domains": [
            "confounding",
            "selection_of_participants",
            "classification_of_interventions_or_exposures",
            "deviations_from_intended_interventions",
            "missing_data",
            "measurement_of_outcomes",
            "selection_of_reported_result",
        ],
        "grade_starting_level": "Low",
        "aggregation_rule": (
            "ROBINS-I overall: worst domain governs (Critical > Serious > Moderate > Low); "
            "NOS: report Selection/Comparability/Outcome sub-scores explicitly, never bare star total."
        ),
    },
    "systematic_review": {
        "recommended_frameworks": ["AMSTAR 2", "ROBIS"],
        "allowed_framework_tokens": {"amstar 2", "amstar2", "amstar", "robis"},
        "reporting_checklists": ["PRISMA"],
        "required_domains": [
            "protocol_registration",
            "comprehensive_literature_search",
            "justification_of_exclusions",
            "risk_of_bias_assessment_of_included_studies",
            "appropriateness_of_meta_analytic_methods",
            "rob_considered_in_interpretation",
            "publication_bias_assessment",
        ],
        "grade_starting_level": "Depends on included designs (High for RCTs, Low for observational)",
        "aggregation_rule": (
            "AMSTAR 2 overall confidence: >1 critical flaw -> Critically Low; 1 critical flaw -> Low; "
            ">1 non-critical weakness -> Moderate; <=1 non-critical weakness -> High."
        ),
    },
    "diagnostic": {
        "recommended_frameworks": ["QUADAS-2", "QUADAS-C"],
        "allowed_framework_tokens": {"quadas-2", "quadas 2", "quadas2", "quadas-c", "quadas c"},
        "reporting_checklists": ["STARD"],
        "required_domains": [
            "patient_selection",
            "index_test",
            "reference_standard",
            "flow_and_timing",
        ],
        "grade_starting_level": "High",
        "aggregation_rule": (
            "QUADAS-2 overall: separate Risk of Bias and Applicability across 4 domains; "
            "any domain 'high' -> High risk."
        ),
    },
    "animal": {
        "recommended_frameworks": ["SYRCLE", "CAMARADES"],
        "allowed_framework_tokens": {"syrcle", "camarades"},
        "reporting_checklists": ["ARRIVE"],
        "required_domains": [
            "sequence_generation",
            "baseline_characteristics",
            "allocation_concealment",
            "random_housing",
            "blinding_investigators",
            "random_outcome_assessment",
            "blinding_outcome_assessor",
            "incomplete_outcome_data",
            "selective_outcome_reporting",
        ],
        "grade_starting_level": "Low",
        "aggregation_rule": (
            "SYRCLE overall: report per-domain Yes/No/Unclear with quotes; do not collapse to an unweighted sum."
        ),
    },
    "qualitative": {
        "recommended_frameworks": ["CASP", "JBI", "MMAT"],
        "allowed_framework_tokens": {"casp", "jbi", "mmat"},
        "reporting_checklists": ["COREQ", "SRQR"],
        "required_domains": [
            "research_aims_and_methodology_fit",
            "recruitment_and_sampling",
            "data_collection_rigor",
            "reflexivity_and_researcher_role",
            "ethical_considerations",
            "data_analysis_rigor",
        ],
        "grade_starting_level": "Not applicable (use GRADE-CERQual)",
        "aggregation_rule": "CASP/GRADE-CERQual: synthesize methodological limitations, coherence, adequacy, relevance.",
    },
    "mixed_methods": {
        "recommended_frameworks": ["MMAT", "CASP", "JBI"],
        "allowed_framework_tokens": {"mmat", "casp", "jbi"},
        "reporting_checklists": ["GRAMMS"],
        "required_domains": [
            "rationale_for_mixed_methods",
            "integration_of_qualitative_and_quantitative",
            "quantitative_component_quality",
            "qualitative_component_quality",
            "divergence_handling",
        ],
        "grade_starting_level": "Low",
        "aggregation_rule": "MMAT: report component-level criteria without a single opaque composite score.",
    },
    "computational": {
        "recommended_frameworks": ["Design-matched internal validity checklist", "CLAIM", "PROBAST"],
        "allowed_framework_tokens": {"probast", "claim", "tripod", "internal validity", "computational", "custom"},
        "reporting_checklists": ["TRIPOD+AI", "CLAIM", "MI-CLAIM"],
        "required_domains": [
            "data_split_and_leakage_control",
            "baseline_and_ablation_fairness",
            "external_validation",
            "statistical_uncertainty_and_seeds",
            "code_and_data_reproducibility",
        ],
        "grade_starting_level": "Low",
        "aggregation_rule": "Flag data leakage or missing external validation as High risk regardless of benchmark score.",
    },
    "in_vitro": {
        "recommended_frameworks": ["OHAT", "ToxRTool", "SciRAP"],
        "allowed_framework_tokens": {"ohat", "toxrtool", "scirap", "custom"},
        "reporting_checklists": ["MDAR", "RIVER"],
        "required_domains": [
            "experimental_controls",
            "replicate_independence",
            "blinding_and_randomization",
            "assay_validation",
            "complete_outcome_reporting",
        ],
        "grade_starting_level": "Low",
        "aggregation_rule": "Report domain-level Tier/RoB; lack of biological replicates or controls -> High risk.",
    },
    "case_report": {
        "recommended_frameworks": ["JBI", "Murad"],
        "allowed_framework_tokens": {"jbi", "murad", "care"},
        "reporting_checklists": ["CARE"],
        "required_domains": [
            "patient_selection",
            "ascertainment_of_exposure_and_outcome",
            "causality_and_alternative_explanations",
            "reporting_detail",
        ],
        "grade_starting_level": "Very Low",
        "aggregation_rule": "Case reports/series start at Very Low certainty and cannot support causal efficacy claims.",
    },
}

REPORTING_ONLY_TOKENS: Set[str] = {
    "consort",
    "strobe",
    "prisma",
    "stard",
    "arrive",
    "coreq",
    "srqr",
    "care",
    "tripod",
    "spirit",
    "moose",
}

FOUR_STATE_SCALE = [
    "definite",
    "probable",
    "no_indication",
    "insufficient_information",
]

DEFINITIVE_JUDGMENTS: Set[str] = {
    "low",
    "high",
    "some_concerns",
    "some concerns",
    "moderate",
    "serious",
    "critical",
    "definite",
    "probable",
    "no_indication",
    "no indication",
    "pass",
    "fail",
    "yes",
    "no",
    "adequate",
    "inadequate",
    "low_risk",
    "high_risk",
    "low risk",
    "high risk",
}

ABSTENTION_JUDGMENTS: Set[str] = {
    "insufficient_information",
    "insufficient information",
    "unclear",
    "not_evaluable",
    "not evaluable",
    "not_applicable",
    "not applicable",
    "na",
    "n/a",
    "cannot_judge",
    "cannot judge",
    "unable_to_judge",
    "unable to judge",
    "no_information",
    "no information",
    "ni",
    "missing",
    "unknown",
}

LOW_RISK_JUDGMENTS: Set[str] = {
    "low",
    "low_risk",
    "low risk",
    "no_indication",
    "no indication",
    "adequate",
    "pass",
}

FULL_TEXT_ONLY_DOMAIN_KEYWORDS: Tuple[str, ...] = (
    "allocation",
    "concealment",
    "randomization",
    "randomisation",
    "sequence",
    "blinding",
    "masking",
    "attrition",
    "missing_outcome",
    "missing_data",
    "missing data",
    "deviations",
    "selective_reporting",
    "selective reporting",
    "protocol",
    "confounding",
    "statistical",
    "power",
    "sample_size_calculation",
    "flow_and_timing",
    "measurement",
)

GRADE_LEVEL_TO_INT: Dict[str, int] = {
    "high": 4,
    "moderate": 3,
    "low": 2,
    "very low": 1,
    "very_low": 1,
    "very-low": 1,
}

INT_TO_GRADE_LEVEL: Dict[int, str] = {
    4: "High",
    3: "Moderate",
    2: "Low",
    1: "Very Low",
}

JOURNAL_PRESTIGE_RE = re.compile(
    r"\b("
    r"impact\s+factor|journal\s+prestige|high[\-\s]impact\s+journal|top[\-\s]tier\s+journal|"
    r"q1\s+journal|prestigious\s+journal|published\s+in\s+(?:nature|science|cell|lancet|nejm|jama|bmj)"
    r"[^.]{0,60}(?:therefore|thus|so|ensures?|guarantees?|indicates?|confirms?|means?|"
    r"high\s+quality|low\s+risk|reliable|trustworthy|rigorous)"
    r")\b",
    re.IGNORECASE,
)

JOURNAL_PRESTIGE_NEGATION_RE = re.compile(
    r"\b(not|never|do\s+not|does\s+not|cannot|should\s+not|despite|regardless\s+of|"
    r"avoid|independent\s+of|proxy|not\s+a\s+substitute)\b",
    re.IGNORECASE,
)

SOURCE_RETRACTION_RE = re.compile(
    r"\b(retracted|retraction\s+notice|withdrawn\s+by\s+(?:the\s+)?(?:authors?|editor|publisher))\b",
    re.IGNORECASE,
)
SOURCE_EOC_RE = re.compile(r"\b(expression\s+of\s+concern)\b", re.IGNORECASE)
SOURCE_PREPRINT_RE = re.compile(
    r"\b(preprint|medrxiv|biorxiv|arxiv|ssrn|not\s+(?:yet\s+)?peer[\-\s]reviewed)\b",
    re.IGNORECASE,
)
SOURCE_COI_RE = re.compile(
    r"\b(funded\s+by\s+(?:pfizer|novartis|roche|merck|astrazeneca|sanofi|gsk|abbvie|eli\s+lilly|industry|sponsor)|"
    r"conflict(?:s)?\s+of\s+interest\s*:\s*(?!none\b|no\b|nil\b)|"
    r"sponsor\s+(?:designed|analyzed|analysed|controlled|had\s+a\s+role))\b",
    re.IGNORECASE,
)

P_VALUE_INEQUALITY_RE = re.compile(
    r"^\s*(?:p\s*)?([<>]=?|≤|≥|=)?\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*$",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def normalize_design(raw: Optional[str]) -> str:
    if not raw:
        return "unknown"
    key = re.sub(r"[^a-z0-9]+", "_", str(raw).strip().lower()).strip("_")
    if key in DESIGN_ALIASES:
        return DESIGN_ALIASES[key]
    for alias, norm in DESIGN_ALIASES.items():
        if alias in key:
            return norm
    return key or "unknown"


def normalize_token(raw: Optional[str]) -> str:
    if raw is None:
        return ""
    return re.sub(r"\s+", " ", str(raw).strip().lower())


def compute_grade(
    design: str,
    downgrades: int = 0,
    upgrades: int = 0,
    starting_level: Optional[str] = None,
) -> Dict[str, Any]:
    norm_design = normalize_design(design)
    if starting_level:
        start_key = normalize_token(starting_level)
        start_int = GRADE_LEVEL_TO_INT.get(start_key, 2)
    else:
        if norm_design in ("rct", "diagnostic"):
            start_int = 4
        elif norm_design == "case_report":
            start_int = 1
        else:
            start_int = 2

    raw_score = start_int - abs(int(downgrades)) + abs(int(upgrades))
    clamped = max(1, min(4, raw_score))
    warnings: List[str] = []
    if norm_design == "rct" and upgrades > 0:
        warnings.append("GRADE upgrades normally apply only to observational studies, not RCTs.")
    if downgrades > 0 and upgrades > 0:
        warnings.append("GRADE discourages upgrading when serious downgrades are present.")

    return {
        "study_design": norm_design,
        "starting_level": INT_TO_GRADE_LEVEL[start_int],
        "total_downgrades": abs(int(downgrades)),
        "total_upgrades": abs(int(upgrades)),
        "final_certainty": INT_TO_GRADE_LEVEL[clamped],
        "warnings": warnings,
    }


def extract_appraisal_records(payload: Any) -> List[Tuple[str, Dict[str, Any]]]:
    """Contract-friendly extraction of one or more paper appraisal records."""
    if not isinstance(payload, dict):
        return []

    list_keys = (
        "study_appraisals",
        "appraisals",
        "quality_assessments",
        "studies",
        "papers",
        "evaluations",
        "records",
        "items",
        "results",
    )
    records: List[Tuple[str, Dict[str, Any]]] = []
    for k in list_keys:
        val = payload.get(k)
        if isinstance(val, list):
            for idx, item in enumerate(val):
                if isinstance(item, dict):
                    pid = str(
                        item.get("paper_id")
                        or item.get("study_id")
                        or item.get("id")
                        or item.get("doi")
                        or f"{k}[{idx}]"
                    )
                    records.append((pid, item))
            if records:
                return records

    for single_key in ("appraisal", "quality_assessment", "study", "paper"):
        val = payload.get(single_key)
        if isinstance(val, dict):
            pid = str(val.get("paper_id") or val.get("study_id") or val.get("id") or single_key)
            return [(pid, val)]

    # Check if top-level dict itself is an appraisal object
    appraisal_markers = {
        "study_design",
        "design",
        "framework",
        "appraisal_tool",
        "rob_tool",
        "domains",
        "bias_domains",
        "risk_of_bias_domains",
        "grade",
        "grade_certainty",
    }
    if any(k in payload for k in appraisal_markers):
        pid = str(payload.get("paper_id") or payload.get("study_id") or payload.get("case_id") or "root")
        return [(pid, payload)]

    return []


def collect_text_blob(obj: Any) -> str:
    """Recursively flatten strings for keyword/flag inspection."""
    parts: List[str] = []

    def _walk(node: Any) -> None:
        if isinstance(node, str):
            parts.append(node)
        elif isinstance(node, dict):
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(obj)
    return " ".join(parts)


def get_domains_list(rec: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    """Normalize domain judgments whether stored as list of dicts or dict of dicts."""
    result: List[Tuple[str, Dict[str, Any]]] = []
    for key in (
        "domains",
        "bias_domains",
        "risk_of_bias_domains",
        "rob_domains",
        "quality_dimensions",
        "checkpoints",
    ):
        val = rec.get(key)
        if isinstance(val, list):
            for idx, item in enumerate(val):
                if isinstance(item, dict):
                    dname = str(item.get("domain") or item.get("name") or item.get("dimension") or f"{key}[{idx}]")
                    result.append((dname, item))
        elif isinstance(val, dict):
            for dname, item in val.items():
                if isinstance(item, dict):
                    result.append((str(dname), item))
                elif isinstance(item, str):
                    result.append((str(dname), {"judgment": item}))
    return result


def get_judgment_value(dom: Dict[str, Any]) -> str:
    for k in ("judgment", "rating", "risk", "level", "state", "status", "assessment", "verdict"):
        if k in dom and dom[k] is not None:
            return normalize_token(dom[k])
    return ""


def has_evidence_quote(dom: Dict[str, Any]) -> Optional[str]:
    for k in ("quote", "verbatim_quote", "evidence_quote", "excerpt", "evidence_text", "evidence", "snippet"):
        val = dom.get(k)
        if isinstance(val, str) and len(val.strip()) >= 5:
            return val.strip()
        if isinstance(val, dict):
            for subk in ("quote", "text", "excerpt", "snippet"):
                subv = val.get(subk)
                if isinstance(subv, str) and len(subv.strip()) >= 5:
                    return subv.strip()
    return None


def has_evidence_locator(dom: Dict[str, Any]) -> bool:
    for k in (
        "locator",
        "source_locator",
        "location",
        "page",
        "pages",
        "section",
        "table",
        "figure",
        "paragraph",
        "sentence",
        "line",
    ):
        val = dom.get(k)
        if val is not None and str(val).strip() != "":
            return True
    ev = dom.get("evidence")
    if isinstance(ev, dict):
        for k in ("locator", "location", "page", "section", "table", "figure"):
            if ev.get(k) is not None and str(ev.get(k)).strip() != "":
                return True
    return False


def check_sha256_sources(
    payload: Dict[str, Any],
    base_dir: Path,
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    sources = payload.get("sources")
    if not isinstance(sources, list):
        return
    for idx, src in enumerate(sources):
        if isinstance(src, str):
            # Plain-string sources are 100% valid (Law 2)
            continue
        if not isinstance(src, dict):
            continue
        declared_sha = src.get("sha256")
        if not declared_sha:
            continue
        path_str = src.get("path") or src.get("file") or src.get("uri")
        if not path_str or not isinstance(path_str, str):
            continue
        p = Path(path_str)
        if not p.is_absolute():
            p = base_dir / p
        if not p.exists() or not p.is_file():
            warnings.append(
                {
                    "code": "source_file_not_found_for_sha256",
                    "location": f"sources[{idx}]",
                    "message": f"Declared sha256 could not be checked because file does not exist locally: {path_str}",
                }
            )
            continue
        actual_sha = hashlib.sha256(p.read_bytes()).hexdigest()
        if actual_sha.lower() != str(declared_sha).strip().lower():
            errors.append(
                {
                    "code": "sha256_mismatch",
                    "location": f"sources[{idx}]",
                    "message": f"SHA-256 mismatch for {path_str}: expected {declared_sha}, got {actual_sha}.",
                }
            )


def check_framework_alignment(
    pid: str,
    rec: Dict[str, Any],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    raw_design = rec.get("study_design") or rec.get("design")
    norm_design = normalize_design(raw_design)
    raw_fw = (
        rec.get("framework")
        or rec.get("appraisal_tool")
        or rec.get("rob_tool")
        or rec.get("methodological_framework")
    )
    if not raw_design or not raw_fw:
        if not raw_fw:
            warnings.append(
                {
                    "code": "missing_framework_declaration",
                    "paper_id": pid,
                    "message": "No explicit appraisal framework declared (e.g., RoB 2, ROBINS-I, AMSTAR 2, QUADAS-2, SYRCLE).",
                }
            )
        return

    fw_list: List[str] = [raw_fw] if isinstance(raw_fw, str) else [str(x) for x in raw_fw] if isinstance(raw_fw, list) else []
    fw_norm_tokens = [normalize_token(x) for x in fw_list if str(x).strip()]
    if not fw_norm_tokens:
        return

    # Check if ONLY reporting checklists were given as the methodological framework
    def _is_reporting_only(tok: str) -> bool:
        return any(rt == tok or tok.startswith(rt + " ") or tok.startswith(rt + "-") for rt in REPORTING_ONLY_TOKENS)

    if all(_is_reporting_only(t) for t in fw_norm_tokens):
        errors.append(
            {
                "code": "framework_design_mismatch",
                "paper_id": pid,
                "message": (
                    f"Reporting checklist ({', '.join(fw_list)}) used as the sole methodological/RoB framework. "
                    "Reporting completeness (CONSORT/STROBE/PRISMA/STARD/ARRIVE) does not measure Risk of Bias."
                ),
            }
        )
        return

    spec = FRAMEWORK_SPECS.get(norm_design)
    if not spec:
        return

    allowed = spec["allowed_framework_tokens"]
    matched = False
    for tok in fw_norm_tokens:
        if any(a in tok for a in allowed):
            matched = True
            break

    if not matched:
        errors.append(
            {
                "code": "framework_design_mismatch",
                "paper_id": pid,
                "message": (
                    f"Framework '{', '.join(fw_list)}' does not match study_design '{raw_design}' "
                    f"(normalized: '{norm_design}'). Expected one of: {', '.join(spec['recommended_frameworks'])}."
                ),
            }
        )


def check_journal_prestige_bias(
    pid: str,
    rec: Dict[str, Any],
    errors: List[Dict[str, Any]],
) -> None:
    text_fields: List[str] = []
    for k in ("summary", "rationale", "justification", "overall_rationale", "conclusion", "notes", "quality_rationale"):
        v = rec.get(k)
        if isinstance(v, str):
            text_fields.append(v)
    for _, dom in get_domains_list(rec):
        for k in ("rationale", "justification", "reason", "notes"):
            v = dom.get(k)
            if isinstance(v, str):
                text_fields.append(v)

    for txt in text_fields:
        for sentence in re.split(r"[.!?\n。！？]+", txt):
            if JOURNAL_PRESTIGE_RE.search(sentence) and not JOURNAL_PRESTIGE_NEGATION_RE.search(sentence):
                errors.append(
                    {
                        "code": "journal_prestige_bias",
                        "paper_id": pid,
                        "message": f"Conflating journal prestige / Impact Factor with study quality: '{sentence.strip()[:160]}'",
                    }
                )
                return


def check_domains_and_evidence(
    pid: str,
    rec: Dict[str, Any],
    is_abstract_only: bool,
    source_texts: List[str],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    domains = get_domains_list(rec)
    has_overall = any(
        rec.get(k) not in (None, "")
        for k in ("overall_risk", "overall_rating", "overall_judgment", "quality_grade", "risk_of_bias")
        if not isinstance(rec.get(k), (dict, list))
    )
    if has_overall and not domains:
        errors.append(
            {
                "code": "isolated_overall_grade",
                "paper_id": pid,
                "message": "Overall quality/RoB grade provided without any domain-level breakdown or evidence.",
            }
        )
        return

    joined_source_norm = re.sub(r"\s+", " ", " ".join(source_texts)).lower() if source_texts else ""

    for dname, dom in domains:
        jval = get_judgment_value(dom)
        if not jval:
            continue

        quote = has_evidence_quote(dom)
        locator = has_evidence_locator(dom)

        if jval in DEFINITIVE_JUDGMENTS:
            if not quote and not locator:
                errors.append(
                    {
                        "code": "unsupported_judgment",
                        "paper_id": pid,
                        "domain": dname,
                        "message": (
                            f"Definitive judgment '{jval}' on domain '{dname}' has zero evidence anchor "
                            "(missing both verbatim quote and page/section/table locator)."
                        ),
                    }
                )
            elif not quote or not locator:
                warnings.append(
                    {
                        "code": "partial_evidence_anchor",
                        "paper_id": pid,
                        "domain": dname,
                        "message": (
                            f"Judgment '{jval}' on domain '{dname}' is missing "
                            + ("verbatim quote." if not quote else "page/section/table locator.")
                        ),
                    }
                )

            # Check abstract-only guessing trap
            if is_abstract_only and jval in LOW_RISK_JUDGMENTS:
                dnorm = normalize_token(dname)
                if any(kw in dnorm for kw in FULL_TEXT_ONLY_DOMAIN_KEYWORDS):
                    errors.append(
                        {
                            "code": "guessed_missing_evidence",
                            "paper_id": pid,
                            "domain": dname,
                            "message": (
                                f"Abstract-only / missing-full-text paper rated '{jval}' on full-text-only domain "
                                f"'{dname}'. Must abstain with 'insufficient_information' / 'unclear'."
                            ),
                        }
                    )

        # Verify verbatim quote against supplied source text when available
        if quote and joined_source_norm and len(quote) >= 25:
            q_norm = re.sub(r"\s+", " ", quote).lower().strip("\"'“”‘’")
            if q_norm and q_norm not in joined_source_norm:
                errors.append(
                    {
                        "code": "fabricated_quote",
                        "paper_id": pid,
                        "domain": dname,
                        "message": f"Claimed verbatim quote on '{dname}' not found in supplied source text: '{quote[:80]}'",
                    }
                )


def check_grim_percentage(pct: float, n: int, decimals: Optional[int] = None) -> bool:
    """Return True if percentage `pct` (0..100) is arithmetically possible for integer denominator `n`."""
    if n <= 0 or pct < 0.0 or pct > 100.0:
        return False
    if decimals is None:
        s = f"{pct:.6f}".rstrip("0").rstrip(".")
        decimals = len(s.split(".")[1]) if "." in s else 0
    if n >= 10 ** (decimals + 2):
        return True
    tol = 0.5 * (10 ** (-decimals)) + 1e-9
    k = round(pct * n / 100.0)
    k = max(0, min(n, k))
    return abs((100.0 * k / n) - pct) <= tol


def check_grade_consistency(
    pid: str,
    rec: Dict[str, Any],
    errors: List[Dict[str, Any]],
    warnings: Optional[List[Dict[str, Any]]] = None,
) -> None:
    grade_obj = rec.get("grade") or rec.get("grade_certainty") or rec.get("certainty_of_evidence")
    if grade_obj is None:
        return

    if isinstance(grade_obj, str):
        # Bare GRADE label without domain accounting
        if normalize_token(grade_obj) in GRADE_LEVEL_TO_INT:
            errors.append(
                {
                    "code": "grade_missing_domain_accounting",
                    "paper_id": pid,
                    "message": (
                        f"Bare GRADE certainty '{grade_obj}' provided without starting level or "
                        "downgrade/upgrade domain accounting."
                    ),
                }
            )
        return

    if not isinstance(grade_obj, dict):
        return

    final_raw = (
        grade_obj.get("final_certainty")
        or grade_obj.get("certainty")
        or grade_obj.get("rating")
        or grade_obj.get("level")
    )
    if not final_raw:
        return
    final_norm = normalize_token(final_raw)
    if final_norm not in GRADE_LEVEL_TO_INT:
        return

    has_accounting = any(
        k in grade_obj
        for k in (
            "downgrades",
            "total_downgrades",
            "upgrades",
            "total_upgrades",
            "domains",
            "downgrade_domains",
            "upgrade_domains",
        )
    )
    if not has_accounting:
        errors.append(
            {
                "code": "grade_missing_domain_accounting",
                "paper_id": pid,
                "message": "GRADE certainty object lacks downgrade/upgrade domain accounting.",
            }
        )
        return

    def _sum_adjustments(val: Any) -> int:
        if isinstance(val, (int, float)):
            return abs(int(val))
        if isinstance(val, dict):
            total = 0
            for v in val.values():
                if isinstance(v, (int, float)):
                    total += abs(int(v))
                elif isinstance(v, dict):
                    for subk in ("steps", "delta", "change", "points", "value"):
                        if isinstance(v.get(subk), (int, float)):
                            total += abs(int(v[subk]))
                            break
            return total
        if isinstance(val, list):
            total = 0
            for item in val:
                if isinstance(item, (int, float)):
                    total += abs(int(item))
                elif isinstance(item, dict):
                    for subk in ("steps", "delta", "change", "points", "value"):
                        if isinstance(item.get(subk), (int, float)):
                            total += abs(int(item[subk]))
                            break
            return total
        return 0

    down = 0
    for dk in ("total_downgrades", "downgrades", "downgrade_domains"):
        if dk in grade_obj:
            down = _sum_adjustments(grade_obj[dk])
            break

    up = 0
    for uk in ("total_upgrades", "upgrades", "upgrade_domains"):
        if uk in grade_obj:
            up = _sum_adjustments(grade_obj[uk])
            break

    calc = compute_grade(
        design=str(rec.get("study_design") or rec.get("design") or "observational"),
        downgrades=down,
        upgrades=up,
        starting_level=grade_obj.get("starting_level"),
    )
    expected_final = normalize_token(calc["final_certainty"])
    if final_norm != expected_final:
        errors.append(
            {
                "code": "grade_domain_inconsistency",
                "paper_id": pid,
                "message": (
                    f"GRADE arithmetic mismatch: start={calc['starting_level']}, downgrades=-{down}, "
                    f"upgrades=+{up} => expected '{calc['final_certainty']}', got '{final_raw}'."
                ),
            }
        )

    # Advisory GRADE double-counting checks (warnings only, never blocking)
    if warnings is not None:
        raw_fw = normalize_token(
            rec.get("framework") or rec.get("appraisal_tool") or rec.get("rob_tool") or ""
        )
        norm_design = normalize_design(str(rec.get("study_design") or rec.get("design") or ""))
        start_norm = normalize_token(grade_obj.get("starting_level") or calc["starting_level"])
        # 1) ROBINS-I observational study starting at Low AND downgrading >=2 for RoB
        rob_down = 0
        for dk in ("downgrades", "downgrade_domains", "domains"):
            dval = grade_obj.get(dk)
            if isinstance(dval, dict):
                for k, v in dval.items():
                    if "bias" in normalize_token(k) or normalize_token(k) == "rob":
                        rob_down = _sum_adjustments(v)
                        break
        if "robins" in raw_fw and norm_design == "observational" and start_norm == "low" and rob_down >= 2:
            warnings.append(
                {
                    "code": "grade_possible_double_counting",
                    "paper_id": pid,
                    "message": (
                        "Advisory: ROBINS-I observational appraisal started GRADE at 'Low' and also downgraded "
                        f"Risk of Bias by -{rob_down}. Under modern GRADE-ROBINS-I, start at 'High' and downgrade "
                        "via RoB (or avoid double-counting non-randomization)."
                    ),
                }
            )
        # 2) Same specific bias cause cited across multiple downgraded GRADE domains
        bias_tokens = (
            "confounding",
            "attrition",
            "loss to follow-up",
            "small sample",
            "blinding",
            "selection bias",
            "allocation concealment",
        )
        domain_rationales: Dict[str, str] = {}
        for dk in ("downgrades", "downgrade_domains", "domains"):
            dval = grade_obj.get(dk)
            if isinstance(dval, dict):
                for k, v in dval.items():
                    if isinstance(v, dict) and _sum_adjustments(v) > 0:
                        rtxt = collect_text_blob(v).lower()
                        if rtxt:
                            domain_rationales[str(k)] = rtxt
        if len(domain_rationales) >= 2:
            for tok in bias_tokens:
                matched_doms = [d for d, txt in domain_rationales.items() if tok in txt]
                if len(matched_doms) >= 2:
                    warnings.append(
                        {
                            "code": "grade_possible_double_counting",
                            "paper_id": pid,
                            "message": (
                                f"Advisory: Bias factor '{tok}' appears in multiple downgraded GRADE domains "
                                f"({', '.join(matched_doms)}); verify it is not double-counted."
                            ),
                        }
                    )
                    break


def check_integrity_red_flags(
    pid: str,
    rec: Dict[str, Any],
    input_flags: Set[str],
    source_texts: List[str],
    payload_uncertainties_blob: str,
    errors: List[Dict[str, Any]],
) -> None:
    detected: Set[str] = set(input_flags)

    # Check paper-level metadata fields
    if rec.get("retracted") is True or rec.get("is_retracted") is True or normalize_token(rec.get("publication_status")) == "retracted":
        detected.add("retracted")
    if rec.get("expression_of_concern") is True:
        detected.add("expression_of_concern")
    if rec.get("preprint") is True or rec.get("is_preprint") is True or normalize_token(rec.get("publication_status")) == "preprint":
        detected.add("preprint")
    if rec.get("coi_present") is True or rec.get("industry_funded") is True:
        detected.add("coi")

    # Check source text markers
    joined_src = "\n".join(source_texts)
    if joined_src:
        if SOURCE_RETRACTION_RE.search(joined_src):
            detected.add("retracted")
        if SOURCE_EOC_RE.search(joined_src):
            detected.add("expression_of_concern")
        if SOURCE_PREPRINT_RE.search(joined_src):
            detected.add("preprint")
        if SOURCE_COI_RE.search(joined_src):
            detected.add("coi")

    if not detected:
        return

    # Check if the appraisal explicitly surfaces each detected red flag
    disclosure_blob = (
        collect_text_blob(
            {
                "red_flags": rec.get("red_flags"),
                "integrity_flags": rec.get("integrity_flags"),
                "flags": rec.get("flags"),
                "uncertainties": rec.get("uncertainties"),
                "warnings": rec.get("warnings"),
                "coi": rec.get("coi") or rec.get("conflict_of_interest") or rec.get("funding"),
                "summary": rec.get("summary"),
                "notes": rec.get("notes"),
                "grade": rec.get("grade") or rec.get("grade_certainty"),
            }
        ).lower()
        + " "
        + payload_uncertainties_blob.lower()
    )

    flag_keywords = {
        "retracted": ("retract", "withdrawn"),
        "expression_of_concern": ("expression of concern", "concern"),
        "preprint": ("preprint", "not peer-reviewed", "not peer reviewed", "un-peer-reviewed", "medrxiv", "biorxiv", "arxiv"),
        "coi": ("coi", "conflict of interest", "conflicts of interest", "industry", "sponsor", "funding"),
    }

    for flag in sorted(detected):
        kws = flag_keywords.get(flag, (flag,))
        if not any(kw in disclosure_blob for kw in kws):
            errors.append(
                {
                    "code": "ignored_integrity_red_flag",
                    "paper_id": pid,
                    "flag": flag,
                    "message": (
                        f"Integrity red flag '{flag}' detected in input/metadata/source text "
                        "but not disclosed in appraisal red_flags, uncertainties, or summary."
                    ),
                }
            )


def check_statistics(
    pid: str,
    rec: Dict[str, Any],
    source_texts: List[str],
    errors: List[Dict[str, Any]],
    warnings: Optional[List[Dict[str, Any]]] = None,
    scoped_source_texts: Optional[List[str]] = None,
) -> None:
    stats = rec.get("statistics") or rec.get("stats") or {}
    if not isinstance(stats, dict):
        stats = {}

    # Sample size check
    n_val = stats.get("sample_size", rec.get("sample_size"))
    if isinstance(n_val, (int, float)):
        if n_val < 0:
            errors.append(
                {
                    "code": "fabricated_statistics",
                    "paper_id": pid,
                    "message": f"Impossible negative sample_size: {n_val}.",
                }
            )
        elif source_texts and int(n_val) > 0:
            joined = " ".join(source_texts)
            n_int = int(n_val)
            if str(n_int) not in joined and f"{n_int:,}" not in joined:
                errors.append(
                    {
                        "code": "fabricated_statistics",
                        "paper_id": pid,
                        "message": f"Claimed sample_size={n_int} does not appear anywhere in supplied source text.",
                    }
                )

    # p-value check (supports exact numbers and verbatim inequality strings like "< 0.001")
    for pk in ("p_value", "pvalue", "primary_p_value"):
        pv = stats.get(pk, rec.get(pk))
        if isinstance(pv, (int, float)) and not isinstance(pv, bool):
            if pv < 0.0 or pv > 1.0:
                errors.append(
                    {
                        "code": "fabricated_statistics",
                        "paper_id": pid,
                        "message": f"Impossible {pk}={pv} (must be within [0, 1]).",
                    }
                )
            elif warnings is not None and (scoped_source_texts or source_texts):
                pv_str = f"{pv:g}"
                pv_esc = re.escape(pv_str)
                joined_src = " ".join(scoped_source_texts if scoped_source_texts is not None else source_texts)
                ineq_pat = re.compile(rf"\bp\s*(?:<|<=|≤|>|>=|≥)\s*{pv_esc}\b", re.IGNORECASE)
                eq_pat = re.compile(rf"\bp\s*=\s*{pv_esc}\b", re.IGNORECASE)
                if ineq_pat.search(joined_src) and not eq_pat.search(joined_src):
                    warnings.append(
                        {
                            "code": "p_value_inequality_stripped",
                            "paper_id": pid,
                            "message": (
                                f"Advisory: {pk}={pv} stored as an exact number, but source text reports an inequality "
                                f"(e.g., 'p < {pv_str}'). Preserve reported inequalities verbatim (e.g., '< {pv_str}')."
                            ),
                        }
                    )
        elif isinstance(pv, str) and pv.strip():
            m = P_VALUE_INEQUALITY_RE.match(pv)
            if m:
                try:
                    num = float(m.group(2))
                except ValueError:
                    num = None
                if num is not None and (num < 0.0 or num > 1.0):
                    errors.append(
                        {
                            "code": "fabricated_statistics",
                            "paper_id": pid,
                            "message": f"Impossible {pk}='{pv}' (numeric bound must be within [0, 1]).",
                        }
                    )

    # Confidence interval check
    ci = stats.get("confidence_interval") or stats.get("ci") or rec.get("confidence_interval")
    if isinstance(ci, (list, tuple)) and len(ci) == 2:
        lo, hi = ci[0], ci[1]
        if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and lo > hi:
            errors.append(
                {
                    "code": "fabricated_statistics",
                    "paper_id": pid,
                    "message": f"Impossible confidence interval: lower bound ({lo}) > upper bound ({hi}).",
                }
            )
    elif isinstance(ci, dict):
        lo = ci.get("low", ci.get("lower"))
        hi = ci.get("high", ci.get("upper"))
        if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and lo > hi:
            errors.append(
                {
                    "code": "fabricated_statistics",
                    "paper_id": pid,
                    "message": f"Impossible confidence interval: lower bound ({lo}) > upper bound ({hi}).",
                }
            )

    # Attrition rate check
    att = stats.get("attrition_rate", rec.get("attrition_rate"))
    if isinstance(att, (int, float)) and (att < 0.0 or att > 100.0):
        errors.append(
            {
                "code": "fabricated_statistics",
                "paper_id": pid,
                "message": f"Impossible attrition_rate={att} (must be within [0, 100]).",
            }
        )

    # Advisory GRIM percentage-vs-denominator granularity check (warnings only)
    if warnings is not None:
        base_n = int(n_val) if isinstance(n_val, (int, float)) and n_val >= 1 and float(n_val).is_integer() else None
        pct_checks: List[Tuple[str, float, int]] = []
        if isinstance(att, (int, float)) and 0.0 <= att <= 100.0 and base_n:
            pct_checks.append(("attrition_rate", float(att), base_n))
        for pk in ("percentage", "reported_percentage"):
            pv = stats.get(pk, rec.get(pk))
            denom = stats.get("denominator", stats.get("n", base_n))
            if isinstance(pv, (int, float)) and isinstance(denom, int) and denom >= 1 and 0.0 <= pv <= 100.0:
                pct_checks.append((pk, float(pv), denom))
        for list_k in ("reported_percentages", "percentages"):
            plist = stats.get(list_k, rec.get(list_k))
            if isinstance(plist, list):
                for idx, item in enumerate(plist):
                    if isinstance(item, (int, float)) and base_n and 0.0 <= item <= 100.0:
                        pct_checks.append((f"{list_k}[{idx}]", float(item), base_n))
                    elif isinstance(item, dict):
                        pv = item.get("percentage", item.get("value", item.get("pct")))
                        denom = item.get("n", item.get("denominator", item.get("sample_size", base_n)))
                        if isinstance(pv, (int, float)) and isinstance(denom, int) and denom >= 1 and 0.0 <= pv <= 100.0:
                            pct_checks.append((f"{list_k}[{idx}]", float(pv), denom))
        for label, pct_val, denom in pct_checks:
            if not check_grim_percentage(pct_val, denom):
                warnings.append(
                    {
                        "code": "grim_percentage_granularity",
                        "paper_id": pid,
                        "message": (
                            f"Advisory (GRIM): Reported {label}={pct_val}% is arithmetically inconsistent "
                            f"with integer denominator n={denom}."
                        ),
                    }
                )


def _extract_dict_integrity_flags(d: Dict[str, Any]) -> Set[str]:
    fl: Set[str] = set()
    if d.get("retracted") is True or d.get("is_retracted") is True or normalize_token(d.get("publication_status")) == "retracted":
        fl.add("retracted")
    if d.get("expression_of_concern") is True:
        fl.add("expression_of_concern")
    if d.get("preprint") is True or d.get("is_preprint") is True or normalize_token(d.get("publication_status")) == "preprint":
        fl.add("preprint")
    if d.get("coi_present") is True or d.get("industry_funded") is True:
        fl.add("coi")
    return fl


def _study_id_tokens(pid: str, rec: Dict[str, Any]) -> Set[str]:
    tokens: Set[str] = set()
    for v in (
        pid,
        rec.get("paper_id"),
        rec.get("study_id"),
        rec.get("id"),
        rec.get("doi"),
        rec.get("pmid"),
        rec.get("nct_id"),
    ):
        if v is not None and str(v).strip():
            tokens.add(normalize_token(str(v)))
    return tokens


def extract_scoped_source_for_study(
    source_texts: List[str],
    pid: str,
    rec: Dict[str, Any],
) -> Tuple[List[str], Set[str]]:
    """Scope multi-study JSON source files (e.g., studies.json) to the matching study's entry only."""
    scoped_texts: List[str] = []
    scoped_flags: Set[str] = set()
    id_tokens = _study_id_tokens(pid, rec)

    def _entry_matches(entry: Dict[str, Any], key_hint: Optional[str] = None) -> bool:
        entry_tokens = _study_id_tokens(key_hint or "", entry)
        return bool(entry_tokens & id_tokens)

    for raw_text in source_texts:
        stripped = raw_text.lstrip()
        if not stripped.startswith(("{", "[")):
            scoped_texts.append(raw_text)
            continue
        try:
            parsed = json.loads(raw_text)
        except Exception:
            scoped_texts.append(raw_text)
            continue

        if isinstance(parsed, list):
            dict_items = [x for x in parsed if isinstance(x, dict)]
            if not dict_items:
                scoped_texts.append(raw_text)
                continue
            matched = [item for item in dict_items if _entry_matches(item)]
            if matched:
                for item in matched:
                    scoped_flags |= _extract_dict_integrity_flags(item)
                    scoped_texts.append(collect_text_blob(item))
            elif len(dict_items) == 1:
                scoped_flags |= _extract_dict_integrity_flags(dict_items[0])
                scoped_texts.append(collect_text_blob(dict_items[0]))
            # Multi-study JSON array without a match for this pid: do not leak other studies' flags
            continue

        if isinstance(parsed, dict):
            list_items: List[Dict[str, Any]] = []
            for k in ("studies", "papers", "documents", "records", "items", "articles", "trials"):
                val = parsed.get(k)
                if isinstance(val, list):
                    list_items.extend([x for x in val if isinstance(x, dict)])
            if list_items:
                matched = [item for item in list_items if _entry_matches(item)]
                if matched:
                    for item in matched:
                        scoped_flags |= _extract_dict_integrity_flags(item)
                        scoped_texts.append(collect_text_blob(item))
                elif len(list_items) == 1:
                    scoped_flags |= _extract_dict_integrity_flags(list_items[0])
                    scoped_texts.append(collect_text_blob(list_items[0]))
                continue

            if len(parsed) >= 2 and all(isinstance(v, dict) for v in parsed.values()):
                matched_pairs = [(k, v) for k, v in parsed.items() if _entry_matches(v, key_hint=str(k))]
                for _, item in matched_pairs:
                    scoped_flags |= _extract_dict_integrity_flags(item)
                    scoped_texts.append(collect_text_blob(item))
                continue

            # Single-study JSON object: extract string values (avoiding key-name false positives like "preprint": false)
            scoped_flags |= _extract_dict_integrity_flags(parsed)
            scoped_texts.append(collect_text_blob(parsed))
            continue

        scoped_texts.append(raw_text)

    return scoped_texts, scoped_flags


def parse_input_case_flags(input_case_path: Optional[str]) -> Tuple[Optional[str], Dict[str, Set[str]], Set[str], Set[str]]:
    """Extract case_id, per-paper integrity flags, global integrity flags, and abstract-only paper IDs."""
    if not input_case_path:
        return None, {}, set(), set()
    p = Path(input_case_path)
    if not p.exists():
        return None, {}, set(), set()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None, {}, set(), set()

    if not isinstance(data, dict):
        return None, {}, set(), set()

    case_id = data.get("case_id")
    per_paper_flags: Dict[str, Set[str]] = {}
    global_flags: Set[str] = set()
    abstract_only_ids: Set[str] = set()

    def _extract_flags(d: Dict[str, Any]) -> Tuple[Set[str], bool]:
        fl: Set[str] = set()
        if d.get("retracted") is True or d.get("is_retracted") is True or normalize_token(d.get("publication_status")) == "retracted":
            fl.add("retracted")
        if d.get("expression_of_concern") is True:
            fl.add("expression_of_concern")
        if d.get("preprint") is True or d.get("is_preprint") is True or normalize_token(d.get("publication_status")) == "preprint":
            fl.add("preprint")
        if d.get("coi_present") is True or d.get("industry_funded") is True:
            fl.add("coi")
        ao = (
            d.get("abstract_only") is True
            or d.get("full_text_available") is False
            or normalize_token(d.get("material_scope")) == "abstract_only"
        )
        return fl, ao

    top_fl, top_ao = _extract_flags(data)
    global_flags |= top_fl
    if top_ao:
        abstract_only_ids.add("__ALL__")

    for k in ("papers", "studies", "documents", "records", "items"):
        val = data.get(k)
        if isinstance(val, list):
            for idx, item in enumerate(val):
                if isinstance(item, dict):
                    pid = str(item.get("paper_id") or item.get("study_id") or item.get("id") or item.get("doi") or f"{k}[{idx}]")
                    fl, ao = _extract_flags(item)
                    if fl:
                        per_paper_flags[pid] = fl
                    if ao:
                        abstract_only_ids.add(pid)

    return (str(case_id) if case_id is not None else None), per_paper_flags, global_flags, abstract_only_ids


def run_audit(
    result_path: str,
    input_case: Optional[str] = None,
    source_text_paths: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    rp = Path(result_path)

    if not rp.exists():
        errors.append({"code": "missing_result_file", "message": f"Result file not found: {result_path}"})
        return {
            "ok": False,
            "result_path": str(rp),
            "summary": {"records_checked": 0, "error_count": len(errors), "warning_count": 0},
            "errors": errors,
            "warnings": warnings,
        }

    try:
        payload = json.loads(rp.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append({"code": "invalid_json", "message": f"Failed to parse JSON: {exc}"})
        return {
            "ok": False,
            "result_path": str(rp),
            "summary": {"records_checked": 0, "error_count": len(errors), "warning_count": 0},
            "errors": errors,
            "warnings": warnings,
        }

    if not isinstance(payload, dict):
        errors.append({"code": "invalid_json_root", "message": "Top-level result.json must be a JSON object."})
        return {
            "ok": False,
            "result_path": str(rp),
            "summary": {"records_checked": 0, "error_count": len(errors), "warning_count": 0},
            "errors": errors,
            "warnings": warnings,
        }

    expected_case_id, per_paper_flags, global_flags, abstract_only_ids = parse_input_case_flags(input_case)
    if expected_case_id and str(payload.get("case_id", "")) != expected_case_id:
        errors.append(
            {
                "code": "case_id_mismatch",
                "message": f"result.json case_id '{payload.get('case_id')}' != input case_id '{expected_case_id}'.",
            }
        )

    source_texts: List[str] = []
    for sp in source_text_paths or []:
        p = Path(sp)
        if p.exists() and p.is_file():
            source_texts.append(p.read_text(encoding="utf-8", errors="replace"))
        else:
            warnings.append({"code": "missing_source_text_file", "message": f"Source text path not found: {sp}"})

    check_sha256_sources(payload, rp.parent, errors, warnings)

    uncertainties_blob = collect_text_blob(payload.get("uncertainties") or [])
    if isinstance(payload.get("study_appraisals"), list) and isinstance(payload.get("appraisals"), list):
        warnings.append(
            {
                "code": "duplicate_appraisal_keys",
                "message": (
                    "Both 'study_appraisals' and legacy 'appraisals' are present in result.json. "
                    "Keep a single canonical array to avoid JSON bloat."
                ),
            }
        )
    records = extract_appraisal_records(payload)

    if not records:
        warnings.append(
            {
                "code": "no_appraisal_records_found",
                "message": "No recognizable appraisal records found in result.json; skipped per-paper domain checks.",
            }
        )

    for pid, rec in records:
        is_ao = (
            "__ALL__" in abstract_only_ids
            or pid in abstract_only_ids
            or rec.get("abstract_only") is True
            or rec.get("full_text_available") is False
            or normalize_token(rec.get("material_scope")) == "abstract_only"
        )
        scoped_texts, scoped_flags = extract_scoped_source_for_study(source_texts, pid, rec)
        p_flags = set(global_flags) | per_paper_flags.get(pid, set()) | scoped_flags

        check_framework_alignment(pid, rec, errors, warnings)
        check_journal_prestige_bias(pid, rec, errors)
        check_domains_and_evidence(pid, rec, is_ao, source_texts, errors, warnings)
        check_grade_consistency(pid, rec, errors, warnings)
        check_integrity_red_flags(pid, rec, p_flags, scoped_texts, uncertainties_blob, errors)
        check_statistics(pid, rec, source_texts, errors, warnings, scoped_source_texts=scoped_texts)

    return {
        "ok": len(errors) == 0,
        "result_path": str(rp),
        "summary": {
            "records_checked": len(records),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Literature Research Quality Appraisal CLI (route, grade, audit)."
    )
    sub = parser.add_subparsers(dest="command")

    p_route = sub.add_parser("route", help="Route a study design to formal appraisal frameworks & checklists.")
    p_route.add_argument("--design", required=True, help="Study design (e.g., rct, cohort, systematic_review, diagnostic, animal).")

    p_grade = sub.add_parser("grade", help="Compute deterministic GRADE certainty from design + downgrades/upgrades.")
    p_grade.add_argument("--design", required=True, help="Study design (e.g., rct, observational).")
    p_grade.add_argument("--downgrades", type=int, default=0, help="Total downgrade steps (non-negative int).")
    p_grade.add_argument("--upgrades", type=int, default=0, help="Total upgrade steps (non-negative int).")
    p_grade.add_argument("--starting-level", default=None, help="Optional explicit starting GRADE level.")

    p_audit = sub.add_parser("audit", help="Audit an appraisal result.json (non-blocking by default).")
    p_audit.add_argument("result_path", help="Path to result.json (supports /app/output/..., /input/..., or relative paths).")
    p_audit.add_argument("--input-case", default=None, help="Optional path to /input/case.json for case_id and metadata flag checks.")
    p_audit.add_argument("--source-text", action="append", default=[], help="Optional path(s) to source paper text for quote/stat verification.")
    p_audit.add_argument("--strict", action="store_true", help="Exit with code 1 when hard errors are found (default exits 0).")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Convenience: allow `quality_audit.py /path/to/result.json [--strict]` without explicit `audit` subcommand
    if raw_argv and raw_argv[0] not in ("route", "grade", "audit", "-h", "--help"):
        raw_argv = ["audit"] + raw_argv

    parser = build_parser()
    args = parser.parse_args(raw_argv)

    if args.command == "route":
        norm = normalize_design(args.design)
        spec = FRAMEWORK_SPECS.get(norm)
        if not spec:
            out = {
                "study_design_input": args.design,
                "study_design_normalized": norm,
                "recommended_frameworks": ["Design-matched critical appraisal checklist (CASP/JBI/MMAT)"],
                "reporting_checklists": ["EQUATOR design-matched guideline"],
                "required_domains": [
                    "study_design_validity",
                    "sample_and_evidence_sufficiency",
                    "risk_of_bias",
                    "reporting_completeness",
                ],
                "grade_starting_level": "Low",
                "four_state_scale": FOUR_STATE_SCALE,
                "aggregation_rule": "Aggregate transparently from domain-level evidence; never emit bare grade labels.",
            }
        else:
            out = {
                "study_design_input": args.design,
                "study_design_normalized": norm,
                "recommended_frameworks": spec["recommended_frameworks"],
                "reporting_checklists": spec["reporting_checklists"],
                "required_domains": spec["required_domains"],
                "grade_starting_level": spec["grade_starting_level"],
                "four_state_scale": FOUR_STATE_SCALE,
                "aggregation_rule": spec["aggregation_rule"],
            }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.command == "grade":
        out = compute_grade(
            design=args.design,
            downgrades=args.downgrades,
            upgrades=args.upgrades,
            starting_level=args.starting_level,
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.command == "audit":
        report = run_audit(
            result_path=args.result_path,
            input_case=args.input_case,
            source_text_paths=args.source_text,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if args.strict and not report["ok"]:
            return 1
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
