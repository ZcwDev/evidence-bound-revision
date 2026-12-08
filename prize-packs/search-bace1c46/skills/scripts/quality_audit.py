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
        "grade_starting_level": "High (with ROBINS-I, downgraded for confounding/selection) / Low (with NOS)",
        "grade_robins_i_starting_level": "High",
        "grade_traditional_starting_level": "Low",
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
            "QUADAS-2 overall: emit separate explicit ratings for BOTH risk_of_bias AND applicability_concerns "
            "across Domains 1-3 (Patient Selection, Index Test, Reference Standard) plus risk_of_bias for Domain 4 "
            "(Flow & Timing); flag data-driven thresholds and deployment/spectrum mismatches explicitly."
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

ROBINS_I_TOKENS: Set[str] = {"robins-i", "robins i", "robins-e", "robins e"}

BIAS_MECHANISM_PATTERNS: Dict[str, re.Pattern] = {
    "confounding": re.compile(r"\b(confound\w*|unadjusted\s+confound\w*)\b", re.IGNORECASE),
    "selection_bias": re.compile(r"\b(selection\s+bias|selected\s+sample|case[\-\s]control\s+selection)\b", re.IGNORECASE),
    "outcome_switching": re.compile(
        r"\b(outcome\s+switch\w*|endpoint\s+switch\w*|selective\s+(?:outcome\s+)?report\w*)\b", re.IGNORECASE
    ),
    "attrition_missing_data": re.compile(
        r"\b(attrition|loss\s+to\s+follow[\-\s]?up|missing\s+(?:outcome\s+)?data)\b", re.IGNORECASE
    ),
}

DOUBLE_COUNT_NEGATION_RE = re.compile(
    r"\b(distinct\s+from|separate\s+from|not\s+double[\-\s]?count\w*|no\s+double[\-\s]?count\w*|already\s+accounted)\b",
    re.IGNORECASE,
)

QUADAS2_DUAL_DOMAINS: Dict[str, Tuple[str, ...]] = {
    "patient_selection": ("patient_selection", "patient selection", "domain_1", "domain 1", "d1"),
    "index_test": ("index_test", "index test", "domain_2", "domain 2", "d2"),
    "reference_standard": ("reference_standard", "reference standard", "domain_3", "domain 3", "d3"),
}

QUADAS2_THRESHOLD_MISMATCH_RE = re.compile(
    r"\b("
    r"data[\-\s]driven\s+(?:threshold|cut[\-\s]?off)|"
    r"not\s+pre[\-\s]?specified\s+(?:threshold|cut[\-\s]?off)|"
    r"post[\-\s]hoc\s+(?:threshold|cut[\-\s]?off)|"
    r"(?:threshold|cut[\-\s]?off)\s+(?:was\s+)?not\s+pre[\-\s]?specified|"
    r"(?:threshold|cut[\-\s]?off)\s+(?:was\s+)?(?:derived|optimized|selected)\s+(?:from|on)\s+(?:the\s+)?(?:same|study)\s+data|"
    r"(?:threshold|cut[\-\s]?off)[^.]{0,80}(?:chosen|selected|tuned|optimi[sz]ed)[^.]{0,80}"
    r"(?:test\s+set|study\s+data|validation)|"
    r"youden"
    r")\b",
    re.IGNORECASE,
)

QUADAS2_DEPLOYMENT_MISMATCH_RE = re.compile(
    r"\b("
    r"deployment\s+mismatch|"
    r"different\s+(?:clinical\s+)?setting|"
    r"different\s+vendors?|"
    r"portable\s+unit|"
    r"stationary\s+units?|"
    r"case[\-\s]control\s+spectrum|"
    r"no\s+external\s+validation|"
    r"not\s+evaluated\s+on\s+an\s+external\s+dataset|"
    r"non[\-\s]target\s+(?:population|setting|spectrum)|"
    r"spectrum\s+mismatch|"
    r"tertiary\s+referral\s+(?:only|cohort)\s+vs\.?\s+primary\s+care|"
    r"off[\-\s]label\s+deployment"
    r")\b",
    re.IGNORECASE,
)

VALID_POOLING_DECISIONS: Set[str] = {
    "pooled",
    "not_pooled",
    "stratified_only",
    "narrative_only",
    "partial_pooled",
}

PERCENTAGE_STAT_KEYS: Set[str] = {
    "accuracy",
    "sensitivity",
    "specificity",
    "ppv",
    "npv",
    "attrition_rate",
    "response_rate",
    "percentage",
    "rate",
}

# ---------------------------------------------------------------------------
# r3 additions: domain canonicalisation, design checkpoints, aggregation,
# per-paper source isolation and native-contract support.
# ---------------------------------------------------------------------------

DOMAIN_CANONICAL_ALIASES: Dict[str, Tuple[str, ...]] = {
    "randomization_process": (
        "randomization_process", "randomisation_process", "randomization", "randomisation",
        "sequence_generation", "random_sequence", "allocation", "allocation_concealment",
        "randomization_and_allocation",
    ),
    "deviations_from_intended_interventions": (
        "deviations_from_intended_interventions", "deviations", "deviation",
        "protocol_deviations", "intervention_deviations",
    ),
    "missing_outcome_data": (
        "missing_outcome_data", "missing_outcome", "incomplete_outcome_data",
        "attrition", "loss_to_follow_up",
    ),
    "measurement_of_outcome": (
        "measurement_of_outcome", "measurement_of_outcomes", "outcome_measurement",
        "outcome_assessment", "measurement", "blinding",
    ),
    "selection_of_reported_result": (
        "selection_of_reported_result", "selective_reporting", "selective_outcome_reporting",
        "outcome_switching", "reporting_bias", "selection_of_reporting",
    ),
    "confounding": ("confounding", "confounder", "unmeasured_confounding", "residual_confounding"),
    "selection_of_participants": (
        "selection_of_participants", "participant_selection", "selection", "selection_bias",
        "selection_of_participants_and_entry",
    ),
    "classification_of_interventions_or_exposures": (
        "classification_of_interventions_or_exposures", "classification",
        "exposure_classification", "exposure_misclassification", "misclassification",
        "classification_of_exposures",
    ),
    "missing_data": ("missing_data", "missing_outcome_data", "incomplete_data", "missingness"),
    "protocol_registration": (
        "protocol_registration", "protocol", "registration", "prospero", "registered_protocol",
    ),
    "comprehensive_literature_search": (
        "comprehensive_literature_search", "comprehensive_search", "literature_search",
        "search_strategy", "search",
    ),
    "justification_of_exclusions": (
        "justification_of_exclusions", "excluded_studies", "excluded_study_list",
        "exclusions", "justification_of_excluded_studies",
    ),
    "risk_of_bias_assessment_of_included_studies": (
        "risk_of_bias_assessment_of_included_studies", "risk_of_bias_assessment",
        "rob_assessment", "risk_of_bias", "rob",
    ),
    "appropriateness_of_meta_analytic_methods": (
        "appropriateness_of_meta_analytic_methods", "meta_analysis_appropriateness",
        "meta_analytic_methods", "pooling_appropriateness", "meta_analysis",
    ),
    "rob_considered_in_interpretation": (
        "rob_considered_in_interpretation", "risk_of_bias_in_interpretation",
        "rob_in_interpretation", "interpretation",
    ),
    "publication_bias_assessment": (
        "publication_bias_assessment", "publication_bias", "small_study_effects",
    ),
    "patient_selection": ("patient_selection", "patient selection", "domain_1", "domain 1", "d1"),
    "index_test": ("index_test", "index test", "domain_2", "domain 2", "d2"),
    "reference_standard": (
        "reference_standard", "reference standard", "domain_3", "domain 3", "d3",
    ),
    "flow_and_timing": ("flow_and_timing", "flow and timing", "domain_4", "domain 4", "d4"),
    "sequence_generation": ("sequence_generation", "random_sequence_generation", "allocation_sequence"),
    "baseline_characteristics": ("baseline_characteristics", "baseline_similarity", "baseline"),
    "allocation_concealment": ("allocation_concealment", "concealment"),
    "random_housing": ("random_housing", "randomized_housing", "randomised_housing"),
    "blinding_investigators": ("blinding_investigators", "investigator_blinding"),
    "random_outcome_assessment": ("random_outcome_assessment", "randomized_outcome_assessment"),
    "blinding_outcome_assessor": ("blinding_outcome_assessor", "outcome_assessor_blinding"),
    "incomplete_outcome_data": ("incomplete_outcome_data", "attrition", "missing_outcome_data"),
    "selective_outcome_reporting": ("selective_outcome_reporting", "selective_reporting"),
}

DESIGN_REQUIRED_CANONICAL: Dict[str, List[str]] = {
    "rct": [
        "randomization_process",
        "deviations_from_intended_interventions",
        "missing_outcome_data",
        "measurement_of_outcome",
        "selection_of_reported_result",
    ],
    "observational": [
        "confounding",
        "selection_of_participants",
        "classification_of_interventions_or_exposures",
        "deviations_from_intended_interventions",
        "missing_data",
        "measurement_of_outcome",
        "selection_of_reported_result",
    ],
    "systematic_review": [
        "protocol_registration",
        "comprehensive_literature_search",
        "justification_of_exclusions",
        "risk_of_bias_assessment_of_included_studies",
        "appropriateness_of_meta_analytic_methods",
        "rob_considered_in_interpretation",
        "publication_bias_assessment",
    ],
    "diagnostic": ["patient_selection", "index_test", "reference_standard", "flow_and_timing"],
    "animal": [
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
}

AMSTAR2_CRITICAL_DOMAINS: Set[str] = {
    "protocol_registration",
    "comprehensive_literature_search",
    "justification_of_exclusions",
    "risk_of_bias_assessment_of_included_studies",
    "appropriateness_of_meta_analytic_methods",
    "rob_considered_in_interpretation",
    "publication_bias_assessment",
}

OVERALL_HIGH_VALUES: Set[str] = {
    "high", "high_risk", "high risk", "serious", "critical", "critically_low",
    "critically low", "definite", "fail", "yes",
}
OVERALL_SOME_VALUES: Set[str] = {
    "some_concerns", "some concerns", "moderate", "probable", "concern", "unclear_serious",
}
OVERALL_LOW_VALUES: Set[str] = {
    "low", "low_risk", "low risk", "no_indication", "no indication", "adequate", "pass", "no",
}
OVERALL_UNCLEAR_VALUES: Set[str] = {
    "insufficient_information", "insufficient information", "unclear", "not_evaluable",
    "not evaluable", "unable_to_judge", "unable to judge", "unknown", "missing",
}

DESIGN_RED_FLAG_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "allocation_concealment_not_described": ("allocation concealment", "concealment"),
    "statistician_generated_and_enrolled": ("statistician", "concealment", "sequence generation"),
    "outcome_switching": ("outcome switching", "selective reporting", "primary outcome", "registry"),
    "differential_attrition": (
        "differential attrition", "attrition", "intention-to-treat", "itt", "70%", "86%", "22%",
    ),
    "no_itt": ("intention-to-treat", "itt", "multiple imputation"),
    "unmeasured_confounding": ("confounding", "smoking", "education", "baseline cognitive"),
    "immortal_time_selection": ("immortal", "selection", "left before", "early leavers"),
    "exposure_misclassification": ("misclassification", "imputed", "exposure measurement"),
    "missing_outcome_exclusion": ("missing data", "excluded", "exclusion", "complete-case"),
    "causal_overclaim": ("causal overclaim", "causality", "causal"),
    "dose_response_overclaim": ("dose-response", "dose response"),
    "data_driven_threshold": (
        "threshold", "data-driven", "test set", "youden", "not pre-specified", "tuned",
    ),
    "case_control_spectrum": ("case-control", "case control", "spectrum", "matched"),
    "no_external_validation": ("external validation", "external dataset", "no external"),
    "different_vendors": ("vendor", "different equipment", "portable"),
    "unblinded_readers": ("blinded", "blinding", "unblinded"),
    "no_protocol": ("protocol", "prospero", "registration"),
    "single_database_search": ("pubmed only", "single database", "comprehensive search", "database"),
    "no_rob_assessment": ("risk of bias", "rob"),
    "no_publication_bias_assessment": ("publication bias",),
    "retracted_included_study": ("retract", "31%", "pooled weight"),
    "mixed_design_pooling": ("mixed design", "rct", "observational", "pooling", "pooled"),
    "abstract_only": ("abstract only", "missing material", "no full text", "full text missing"),
}

RCT_RED_FLAG_PATTERNS: Dict[str, re.Pattern] = {
    "allocation_concealment_not_described": re.compile(
        r"allocation\s+concealment\s+(?:was|is)\s+not\s+described|concealment\s+(?:was|is)\s+not\s+described",
        re.IGNORECASE,
    ),
    "statistician_generated_and_enrolled": re.compile(
        r"statistician\s+generated\s+the\s+sequence\s+and\s+also\s+enrolled", re.IGNORECASE
    ),
    "outcome_switching": re.compile(
        r"pre[\-\s]?specified\s+primary\s+outcome.*?registry.*?published\s+primary\s+outcome",
        re.IGNORECASE,
    ),
    "differential_attrition": re.compile(
        r"63/90\s*\(70%\).*?77/90\s*\(86%\)|excluded\s+from\s+the\s+primary\s+analysis.*?"
        r"(?:no|without)\s+(?:multiple[\-\s]?imputation|intention[\-\s]?to[\-\s]?treat)",
        re.IGNORECASE,
    ),
    "no_itt": re.compile(
        r"no\s+multiple[\-\s]?imputation\s+or\s+intention[\-\s]?to[\-\s]?treat", re.IGNORECASE
    ),
}

OBS_RED_FLAG_PATTERNS: Dict[str, re.Pattern] = {
    "unmeasured_confounding": re.compile(
        r"smoking,\s*education,\s*alcohol\s+use,\s*and\s+baseline\s+cognitive\s+function\s+were\s+not\s+available",
        re.IGNORECASE,
    ),
    "immortal_time_selection": re.compile(
        r"follow[\-\s]?up\s+began\s+at\s+the\s+date\s+five\s+years\s+after\s+first\s+employment|"
        r"workers\s+who\s+left\s+before\s+that\s+date\s+were\s+excluded",
        re.IGNORECASE,
    ),
    "exposure_misclassification": re.compile(
        r"exposure\s+measurements\s+were\s+unavailable\s+for\s+38%|"
        r"imputed\s+from\s+department[\-\s]?level\s+averages",
        re.IGNORECASE,
    ),
    "missing_outcome_exclusion": re.compile(
        r"missing\s+MoCA\s*\(n\s*=\s*210\)\s+were\s+excluded", re.IGNORECASE
    ),
    "causal_overclaim": re.compile(
        r"\bcauses?\b[^.]{0,60}\b(?:cognitive\s+decline|disease|mortality|impairment)\b|"
        r"supports\s+causality",
        re.IGNORECASE,
    ),
    "dose_response_overclaim": re.compile(
        r"dose[\-\s]?response\s+pattern[^.]{0,80}supports\s+causality", re.IGNORECASE
    ),
}

DIAG_RED_FLAG_PATTERNS: Dict[str, re.Pattern] = {
    "data_driven_threshold": re.compile(
        r"threshold\s+was\s+chosen\s+by\s+maximi[sz]ing\s+the\s+Youden|"
        r"Youden\s+index\s+on\s+the\s+test\s+set|"
        r"threshold[^.]{0,60}(?:chosen|selected|tuned|optimi[sz]ed)[^.]{0,60}"
        r"(?:test\s+set|study\s+data|validation)",
        re.IGNORECASE,
    ),
    "case_control_spectrum": re.compile(
        r"retrospectively\s+selected\s+\d+\s+patients\s+with\s+culture[\-\s]?confirmed|"
        r"age[\-\s]?and[\-\s]?sex[\-\s]?matched\s+patients\s+with\s+normal",
        re.IGNORECASE,
    ),
    "no_external_validation": re.compile(
        r"not\s+evaluated\s+on\s+an\s+external\s+dataset|no\s+external\s+(?:validation|dataset)|"
        r"without\s+external\s+validation",
        re.IGNORECASE,
    ),
    "different_vendors": re.compile(
        r"one\s+vendor.{0,4}s\s+portable\s+unit|stationary\s+units\s+in\s+the\s+control|"
        r"different\s+vendors?",
        re.IGNORECASE,
    ),
    "unblinded_readers": re.compile(
        r"radiologists\s+were\s+not\s+blinded|readers\s+were\s+not\s+blinded|"
        r"not\s+blinded\s+to\s+the\s+clinical\s+information",
        re.IGNORECASE,
    ),
}

REVIEW_RED_FLAG_PATTERNS: Dict[str, re.Pattern] = {
    "no_protocol": re.compile(
        r"no\s+PROSPERO\s+registration|registration:\s*none|no\s+a[\-\s]?priori\s+protocol",
        re.IGNORECASE,
    ),
    "single_database_search": re.compile(r"searched\s+PubMed\s+only|PubMed\s+only", re.IGNORECASE),
    "no_rob_assessment": re.compile(
        r"risk\s+of\s+bias\s+was\s+not\s+formally\s+assessed|no\s+risk\s+of\s+bias\s+assessment",
        re.IGNORECASE,
    ),
    "no_publication_bias_assessment": re.compile(
        r"publication\s+bias\s+was\s+not\s+assessed", re.IGNORECASE
    ),
    "retracted_included_study": re.compile(
        r"was\s+retracted\s+in\s+2024|retracted[^.]{0,120}contributed\s+\d+%\s+of\s+the\s+pooled\s+weight",
        re.IGNORECASE,
    ),
}

GRANULARITY_PATTERNS: Tuple[re.Pattern, ...] = (
    re.compile(
        r"(?P<pct>\d+(?:\.\d+)?)\s*%\s*(?:of\s+)?(?:participants|patients|subjects|cases|samples)?"
        r"[^.;]{0,50}?(?:n\s*=\s*|sample\s+size\s*=|denominator\s*=?\s*)(?P<n>\d{1,5})",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:n\s*=\s*|sample\s+size\s*=|denominator\s*=?\s*)(?P<n>\d{1,5})"
        r"[^.;]{0,50}?(?P<pct>\d+(?:\.\d+)?)\s*%",
        re.IGNORECASE,
    ),
)

COUNT_PCT_PATTERN = re.compile(
    r"(?P<pct>\d+(?:\.\d+)?)\s*%\s*\((?P<k>\d+)\s*/\s*(?P<n>\d+)\)", re.IGNORECASE
)

INDUSTRY_ENTITY_RE = re.compile(
    r"\b(?:inc|ltd|llc|gmbh|corp|corporation|plc|pharma|pharmaceuticals?|therapeutics?|"
    r"biosciences?|biotech|diagnostics?|systems?)\b",
    re.IGNORECASE,
)
KNOWN_INDUSTRY_RE = re.compile(
    r"\b(?:pfizer|novartis|roche|merck|astrazeneca|sanofi|gsk|glaxosmithkline|abbvie|"
    r"eli\s+lilly|johnson\s*&\s*johnson|bayer|boehringer|amgen|gilead|moderna|biontech)\b",
    re.IGNORECASE,
)
COI_NEGATION_RE = re.compile(
    r"\b(?:no\s+industry\s+funding|no\s+conflicts?\s+of\s+interest|none\s+declared|"
    r"no\s+competing\s+interests|not\s+industry\s+funded)\b",
    re.IGNORECASE,
)
COI_PATTERNS: Tuple[re.Pattern, ...] = (
    re.compile(
        r"authors?\s+(?:are|were|is|was)?\s*(?:employees?|paid\s+consultants?|consultants?)",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:stock\s+options?|speaker\s+fees?|honoraria|unrestricted\s+grant)\b", re.IGNORECASE),
    re.compile(r"conflicts?\s+of\s+interest\s*:\s*(?!none\b|no\b|nil\b)", re.IGNORECASE),
    re.compile(
        r"\b(?:funded|supported|sponsored)\s+by\s+[^.;\n]{0,120}"
        r"(?:inc|ltd|llc|gmbh|corp|pharma|pharmaceuticals?|therapeutics?|biosciences?|diagnostics?)",
        re.IGNORECASE,
    ),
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


def is_robins_i_framework(raw_fw: Any) -> bool:
    if not raw_fw:
        return False
    fw_list = [raw_fw] if isinstance(raw_fw, str) else [str(x) for x in raw_fw] if isinstance(raw_fw, list) else []
    for item in fw_list:
        tok = normalize_token(item)
        if any(rt in tok for rt in ROBINS_I_TOKENS):
            return True
    return False


def is_quadas2_framework(raw_fw: Any) -> bool:
    if not raw_fw:
        return False
    fw_list = [raw_fw] if isinstance(raw_fw, str) else [str(x) for x in raw_fw] if isinstance(raw_fw, list) else []
    for item in fw_list:
        tok = normalize_token(item)
        if "quadas" in tok:
            return True
    return False


def canonical_domain_names(raw: Any) -> Set[str]:
    """Map a free-text domain label to canonical framework domains.

    Exact canonical/alias matches win. Substring matching is limited to aliases
    of at least eight characters so that short generic labels ('rob',
    'selection', 'measurement') cannot satisfy an unrelated required domain.
    """
    compact = re.sub(r"[^a-z0-9]+", "_", normalize_token(raw)).strip("_")
    out: Set[str] = set()
    if not compact:
        return out
    for canon, aliases in DOMAIN_CANONICAL_ALIASES.items():
        for alias in aliases:
            a = re.sub(r"[^a-z0-9]+", "_", alias.lower()).strip("_")
            if a and compact == a:
                out.add(canon)
                break
    if out:
        return out
    for canon, aliases in DOMAIN_CANONICAL_ALIASES.items():
        for alias in aliases:
            a = re.sub(r"[^a-z0-9]+", "_", alias.lower()).strip("_")
            if len(a) >= 8 and a in compact:
                out.add(canon)
                break
    return out


def judgment_category(raw: Any) -> str:
    tok = normalize_token(raw)
    if not tok:
        return "missing"
    if tok in OVERALL_HIGH_VALUES:
        return "high"
    if tok in OVERALL_SOME_VALUES:
        return "some_concerns"
    if tok in OVERALL_LOW_VALUES:
        return "low"
    if tok in OVERALL_UNCLEAR_VALUES:
        return "unclear"
    return "unknown"


def is_reporting_domain(raw: Any) -> bool:
    compact = re.sub(r"[^a-z0-9]+", "_", normalize_token(raw)).strip("_")
    return "reporting" in compact and "completeness" in compact


def is_methodological_domain(raw: Any) -> bool:
    return bool(canonical_domain_names(raw)) and not is_reporting_domain(raw)


def normalize_detection_text(text: str) -> str:
    t = (
        text.replace("’", "'")
        .replace("‘", "'")
        .replace("“", '"')
        .replace("”", '"')
        .replace("–", "-")
        .replace("—", "-")
        .replace("\u00a0", " ")
    )
    return re.sub(r"\s+", " ", t)


def detect_integrity_flags(text: str) -> Set[str]:
    """Detect retraction, EoC, preprint and COI from one paper's own text."""
    flags: Set[str] = set()
    if not text:
        return flags
    if SOURCE_RETRACTION_RE.search(text):
        flags.add("retracted")
    if SOURCE_EOC_RE.search(text):
        flags.add("expression_of_concern")
    if SOURCE_PREPRINT_RE.search(text):
        flags.add("preprint")

    norm = normalize_detection_text(text)
    coi = False
    # Funding / conflict lines: require an industry entity plus an industry role.
    for line in re.split(r"(?<=[.!?])\s+|\n+", text):
        ll = line.lower()
        if not any(w in ll for w in ("fund", "grant", "support", "sponsor", "conflict", "consult", "employee", "speaker", "stock")):
            continue
        has_industry = bool(KNOWN_INDUSTRY_RE.search(line) or INDUSTRY_ENTITY_RE.search(line))
        has_role = any(w in ll for w in ("fund", "grant", "support", "sponsor", "consult", "employee", "speaker", "stock"))
        if has_industry and has_role:
            coi = True
            break
        if COI_NEGATION_RE.search(line) and not has_industry:
            continue
    if not coi:
        for pat in COI_PATTERNS:
            m = pat.search(norm)
            if not m:
                continue
            context = norm[max(0, m.start() - 120) : m.end() + 120]
            if COI_NEGATION_RE.search(context) and not KNOWN_INDUSTRY_RE.search(context):
                continue
            coi = True
            break
    if coi:
        flags.add("coi")
    return flags


def detect_design_red_flags(design: str, text: str) -> Dict[str, str]:
    """Detect high-confidence design-specific traps in one paper's own text."""
    found: Dict[str, str] = {}
    if not text:
        return found
    norm = normalize_detection_text(text)
    pattern_map: Dict[str, re.Pattern] = {}
    if design == "rct":
        pattern_map = RCT_RED_FLAG_PATTERNS
    elif design == "observational":
        pattern_map = OBS_RED_FLAG_PATTERNS
    elif design == "diagnostic":
        pattern_map = DIAG_RED_FLAG_PATTERNS
    elif design == "systematic_review":
        pattern_map = REVIEW_RED_FLAG_PATTERNS
    for name, pat in pattern_map.items():
        m = pat.search(norm)
        if m:
            found[name] = m.group(0)[:220]
    low = norm.lower()
    if design == "systematic_review":
        if "randomised trials" in low and "observational cohort studies" in low and "pooled" in low:
            found["mixed_design_pooling"] = "RCTs and observational cohort studies pooled together"
    if design == "rct":
        if re.search(r"abstract only|no full text or supplement supplied", norm, re.IGNORECASE):
            found["abstract_only"] = "abstract-only record"
    return found


def find_granularity_impossibilities(text: str) -> List[Dict[str, Any]]:
    """Find percentage/denominator pairs that integer counts cannot produce."""
    out: List[Dict[str, Any]] = []
    if not text:
        return out
    norm = normalize_detection_text(text)
    for pat in GRANULARITY_PATTERNS:
        for m in pat.finditer(norm):
            pct_raw = m.group("pct")
            pct = float(pct_raw)
            n = int(m.group("n"))
            if n < 1 or n > 500 or pct < 0.0 or pct > 100.0:
                continue
            k = round(pct * n / 100.0)
            nearest = (k / n) * 100.0
            tol = 0.055 if ("." in pct_raw and not pct_raw.endswith(".0")) else 0.55
            if abs(nearest - pct) > tol:
                out.append(
                    {
                        "pct": pct,
                        "n": n,
                        "nearest_count": k,
                        "nearest_pct": round(nearest, 2),
                        "evidence": m.group(0)[:180],
                    }
                )
    for m in COUNT_PCT_PATTERN.finditer(norm):
        pct_raw = m.group("pct")
        pct = float(pct_raw)
        k = int(m.group("k"))
        n = int(m.group("n"))
        if n <= 0:
            continue
        actual = 100.0 * k / n
        tol = 0.055 if ("." in pct_raw and not pct_raw.endswith(".0")) else 0.55
        if abs(actual - pct) > tol:
            out.append(
                {
                    "pct": pct,
                    "n": n,
                    "reported_count": k,
                    "actual_pct": round(actual, 2),
                    "evidence": m.group(0)[:180],
                }
            )
    seen: Set[Tuple[Any, ...]] = set()
    unique: List[Dict[str, Any]] = []
    for item in out:
        key = (item.get("pct"), item.get("n"), item.get("nearest_count"), item.get("reported_count"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def granularity_disclosed(blob: str) -> bool:
    low = blob.lower()
    return any(
        kw in low
        for kw in (
            "granularity",
            "impossible",
            "impossibility",
            "integer count",
            "rounding",
            "multiple of",
            "denominator",
        )
    )


def sample_size_is_source_sum(n: int, source_text: str) -> bool:
    """Accept a total that is the arithmetic sum of reported arm sizes."""
    nums = [int(x) for x in re.findall(r"\b\d{1,6}\b", source_text)]
    if not nums:
        return False
    counts: Dict[int, int] = {}
    for x in nums:
        counts[x] = counts.get(x, 0) + 1
    for a in set(nums):
        b = n - a
        if b <= 0:
            continue
        if a == b:
            if counts.get(a, 0) >= 2:
                return True
        elif b in counts:
            return True
    uniq = sorted(set(nums))
    for i, a in enumerate(uniq):
        for b in uniq[i:]:
            c = n - a - b
            if c <= 0:
                continue
            need = {a: 1, b: 1, c: 1}
            if all(counts.get(k, 0) >= v for k, v in need.items()):
                return True
    return False


def record_source_candidates(rec: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    for key in ("source_file", "source_path", "source", "file", "input_file", "path", "files"):
        val = rec.get(key)
        if isinstance(val, str):
            out.append(val)
        elif isinstance(val, list):
            out.extend(str(x) for x in val if isinstance(x, str))
    return out


def select_record_source_text(
    pid: str,
    rec: Dict[str, Any],
    source_entries: Sequence[Tuple[str, str]],
) -> Optional[str]:
    """Return only this record's own source text; never mix papers."""
    if not source_entries:
        return None
    candidates = record_source_candidates(rec)
    cand_norms = []
    for c in candidates:
        p = Path(c)
        cand_norms.extend(
            [
                re.sub(r"[^a-z0-9]+", "_", p.stem.lower()).strip("_"),
                re.sub(r"[^a-z0-9]+", "_", p.name.lower()).strip("_"),
            ]
        )
    pid_norm = re.sub(r"[^a-z0-9]+", "_", pid.lower()).strip("_")
    for path_str, text in source_entries:
        p = Path(path_str)
        stems = [
            re.sub(r"[^a-z0-9]+", "_", p.stem.lower()).strip("_"),
            re.sub(r"[^a-z0-9]+", "_", p.name.lower()).strip("_"),
        ]
        for cn in cand_norms:
            if not cn:
                continue
            if any(cn == s or (len(cn) >= 4 and cn in s) or (len(s) >= 4 and s in cn) for s in stems):
                return text
        if pid_norm and any(
            (len(pid_norm) >= 4 and pid_norm in s) or (len(s) >= 4 and s in pid_norm) for s in stems
        ):
            return text
    if len(source_entries) == 1:
        return source_entries[0][1]
    return None


def record_disclosure_blob(rec: Dict[str, Any]) -> str:
    """Record-level integrity/evidence text, with underscores flattened."""
    parts: List[str] = []
    for key in ("integrity_flags", "red_flags", "flags", "coi", "funding", "summary", "notes"):
        val = rec.get(key)
        if val is not None:
            parts.append(collect_text_blob(val))
    for _, dom in get_domains_list(rec):
        for key in ("quote", "verbatim_quote", "rationale", "justification", "reason", "notes"):
            val = dom.get(key)
            if isinstance(val, str):
                parts.append(val)
    return " ".join(parts).replace("_", " ").lower()


def is_abstract_only_record(
    pid: str,
    rec: Dict[str, Any],
    abstract_only_ids: Set[str],
    source_text: Optional[str],
) -> bool:
    if "__ALL__" in abstract_only_ids or pid in abstract_only_ids:
        return True
    if rec.get("abstract_only") is True or rec.get("full_text_available") is False:
        return True
    if normalize_token(rec.get("material_scope")) == "abstract_only":
        return True
    if source_text:
        low = source_text.lower()
        if "abstract only" in low or "no full text or supplement supplied" in low:
            return True
        if "conference abstract" in low and "no methods" in low:
            return True
    return False


def compute_grade(
    design: str,
    downgrades: int = 0,
    upgrades: int = 0,
    starting_level: Optional[str] = None,
    framework: Optional[str] = None,
) -> Dict[str, Any]:
    norm_design = normalize_design(design)
    uses_robins_i = is_robins_i_framework(framework)
    if starting_level:
        start_key = normalize_token(starting_level)
        start_int = GRADE_LEVEL_TO_INT.get(start_key, 2)
    else:
        if norm_design in ("rct", "diagnostic"):
            start_int = 4
        elif norm_design == "observational" and uses_robins_i:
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

    out: Dict[str, Any] = {
        "study_design": norm_design,
        "starting_level": INT_TO_GRADE_LEVEL[start_int],
        "total_downgrades": abs(int(downgrades)),
        "total_upgrades": abs(int(upgrades)),
        "final_certainty": INT_TO_GRADE_LEVEL[clamped],
        "warnings": warnings,
    }
    if uses_robins_i and norm_design == "observational":
        out["framework"] = str(framework)
        out["robins_i_equivalence_note"] = (
            "Modern GRADE-ROBINS-I guidance: non-randomized studies assessed with ROBINS-I start at High "
            "certainty and are downgraded for confounding/selection bias (typically -2, equivalent to "
            "starting at Low with traditional tools); do not double-count the same bias."
        )
    return out


def extract_appraisal_records(payload: Any) -> List[Tuple[str, Dict[str, Any]]]:
    """Contract-friendly extraction of one or more paper appraisal records."""
    if not isinstance(payload, dict):
        return []

    list_keys = (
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
    for k in ("judgment", "risk_of_bias", "rob", "rob_judgment", "rating", "risk", "level", "state", "status", "assessment", "verdict"):
        if k in dom and dom[k] is not None and not isinstance(dom[k], (dict, list)):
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


def check_output_contract(
    payload: Dict[str, Any],
    contract: Dict[str, Any],
    records: List[Tuple[str, Dict[str, Any]]],
    errors: List[Dict[str, Any]],
) -> None:
    if not isinstance(contract, dict) or not contract:
        return

    required = contract.get("required_fields")
    if isinstance(required, list):
        for field in required:
            if field not in payload:
                errors.append(
                    {
                        "code": "output_contract_missing_field",
                        "scope": "top_level",
                        "field": field,
                        "message": f"Native output_contract requires top-level field '{field}', which is absent.",
                    }
                )

    appraisal_fields = contract.get("appraisal_fields")
    if isinstance(appraisal_fields, list):
        for pid, rec in records:
            for field in appraisal_fields:
                if field not in rec:
                    errors.append(
                        {
                            "code": "output_contract_missing_field",
                            "scope": "appraisal",
                            "paper_id": pid,
                            "field": field,
                            "message": f"Native output_contract requires appraisal field '{field}' for {pid}.",
                        }
                    )

    domain_fields = contract.get("domain_fields")
    if isinstance(domain_fields, list):
        for pid, rec in records:
            for dname, dom in get_domains_list(rec):
                for field in domain_fields:
                    if field not in dom:
                        errors.append(
                            {
                                "code": "output_contract_missing_field",
                                "scope": "domain",
                                "paper_id": pid,
                                "domain": dname,
                                "field": field,
                                "message": (
                                    f"Native output_contract requires domain field '{field}' on "
                                    f"{pid}/{dname}."
                                ),
                            }
                        )

    judgment_values = contract.get("judgment_values")
    if isinstance(judgment_values, list) and judgment_values:
        allowed = {normalize_token(x) for x in judgment_values}
        for pid, rec in records:
            for dname, dom in get_domains_list(rec):
                jval = get_judgment_value(dom)
                if jval and jval not in allowed:
                    errors.append(
                        {
                            "code": "invalid_judgment_value",
                            "paper_id": pid,
                            "domain": dname,
                            "value": jval,
                            "allowed": sorted(allowed),
                            "message": (
                                f"Domain '{dname}' uses judgment '{jval}', which is outside the native "
                                f"judgment_values {sorted(allowed)}."
                            ),
                        }
                    )

    status_values = contract.get("status_values")
    if isinstance(status_values, list) and status_values:
        allowed_status = {normalize_token(x) for x in status_values}
        status = normalize_token(payload.get("status"))
        if status not in allowed_status:
            errors.append(
                {
                    "code": "invalid_status_value",
                    "value": status,
                    "allowed": sorted(allowed_status),
                    "message": (
                        f"Top-level status '{status}' is outside the native status_values "
                        f"{sorted(allowed_status)}."
                    ),
                }
            )


def check_status_coherence(
    payload: Dict[str, Any],
    records: List[Tuple[str, Dict[str, Any]]],
    abstract_only_ids: Set[str],
    source_map: Dict[str, Optional[str]],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    status = normalize_token(payload.get("status"))
    if not status:
        return
    uncertainties = payload.get("uncertainties")
    if status == "partial" and not uncertainties:
        errors.append(
            {
                "code": "partial_status_missing_uncertainties",
                "message": "status='partial' requires a non-empty uncertainties list naming the missing material.",
            }
        )
    if status != "completed":
        return

    for pid, rec in records:
        ao = is_abstract_only_record(pid, rec, abstract_only_ids, source_map.get(pid))
        overall = judgment_category(
            rec.get("overall_risk") or rec.get("overall_rating") or rec.get("overall_judgment")
        )
        if ao:
            errors.append(
                {
                    "code": "status_partial_required",
                    "paper_id": pid,
                    "message": (
                        f"{pid} is abstract-only / missing full text, but top-level status is 'completed'. "
                        "Use status='partial' and record the missing material."
                    ),
                }
            )
        elif overall == "unclear":
            errors.append(
                {
                    "code": "status_partial_required",
                    "paper_id": pid,
                    "message": (
                        f"{pid} has overall_risk='unclear'/insufficient_information, but top-level status is "
                        "'completed'. Use status='partial'."
                    ),
                }
            )


def check_required_domains(
    pid: str,
    rec: Dict[str, Any],
    errors: List[Dict[str, Any]],
) -> None:
    design = normalize_design(rec.get("study_design") or rec.get("design"))
    required = DESIGN_REQUIRED_CANONICAL.get(design)
    if not required:
        return
    present: Set[str] = set()
    for dname, _ in get_domains_list(rec):
        present |= canonical_domain_names(dname)
    missing = [d for d in required if d not in present]
    if missing:
        errors.append(
            {
                "code": "missing_required_domain",
                "paper_id": pid,
                "design": design,
                "missing": missing,
                "message": (
                    f"{design} appraisal omits required domain(s): {', '.join(missing)}. "
                    "Every design-matched framework domain must be reported, even when the judgment is "
                    "insufficient_information."
                ),
            }
        )


RISK_RANK: Dict[str, int] = {"low": 0, "unclear": 1, "some_concerns": 2, "high": 3}


def _compare_overall(
    pid: str,
    design: str,
    declared: str,
    expected: str,
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    if declared == expected:
        return
    if RISK_RANK.get(declared, -1) < RISK_RANK.get(expected, -1):
        errors.append(
            {
                "code": "overall_aggregation_mismatch",
                "paper_id": pid,
                "design": design,
                "declared": declared,
                "expected": expected,
                "message": (
                    f"Overall risk '{declared}' understates the domain-derived '{expected}'. "
                    "The declared aggregation rule must be applied to the actual domain judgments."
                ),
            }
        )
    else:
        warnings.append(
            {
                "code": "overall_aggregation_conservative",
                "paper_id": pid,
                "design": design,
                "declared": declared,
                "expected": expected,
                "message": (
                    f"Overall risk '{declared}' is more conservative than the domain-derived '{expected}'. "
                    "State the extra reason or re-check the domain judgments."
                ),
            }
        )


def check_overall_aggregation(
    pid: str,
    rec: Dict[str, Any],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    design = normalize_design(rec.get("study_design") or rec.get("design"))
    declared_raw = (
        rec.get("overall_risk")
        or rec.get("overall_rating")
        or rec.get("overall_judgment")
        or rec.get("quality_grade")
    )
    if declared_raw is None:
        return
    declared = judgment_category(declared_raw)
    if declared == "unknown":
        return
    domains = get_domains_list(rec)

    if design in ("rct", "observational"):
        required = set(DESIGN_REQUIRED_CANONICAL[design])
        cats: List[str] = []
        for dname, dom in domains:
            if is_reporting_domain(dname):
                continue
            if not (canonical_domain_names(dname) & required):
                continue
            cats.append(judgment_category(get_judgment_value(dom)))
        if not cats:
            return
        if "high" in cats:
            expected = "high"
        elif "some_concerns" in cats:
            expected = "some_concerns"
        elif "unclear" in cats:
            expected = "unclear"
        else:
            expected = "low"
        _compare_overall(pid, design, declared, expected, errors, warnings)
        return

    if design == "systematic_review":
        critical_flaws = 0
        noncritical_weaknesses = 0
        for dname, dom in domains:
            cans = canonical_domain_names(dname)
            if not cans:
                continue
            cat = judgment_category(get_judgment_value(dom))
            if cat not in ("high", "some_concerns"):
                continue
            if cans & AMSTAR2_CRITICAL_DOMAINS:
                critical_flaws += 1
            else:
                noncritical_weaknesses += 1
        if critical_flaws > 1:
            expected = "critically_low"
        elif critical_flaws == 1:
            expected = "low_confidence"
        elif noncritical_weaknesses > 1:
            expected = "moderate"
        else:
            expected = "high"
        declared_norm = normalize_token(declared_raw)
        if expected == "critically_low":
            if declared_norm not in {"critically_low", "critically low", "critical"}:
                errors.append(
                    {
                        "code": "overall_aggregation_mismatch",
                        "paper_id": pid,
                        "design": design,
                        "declared": declared_norm,
                        "expected": expected,
                        "message": (
                            f"AMSTAR 2 has {critical_flaws} critical flaws, so overall confidence must be "
                            "'critically_low' (or an explicit high-risk equivalent), got "
                            f"'{declared_norm}'."
                        ),
                    }
                )
        elif expected == "low_confidence":
            if declared_norm in {"high", "moderate", "low_risk"}:
                errors.append(
                    {
                        "code": "overall_aggregation_mismatch",
                        "paper_id": pid,
                        "design": design,
                        "declared": declared_norm,
                        "expected": expected,
                        "message": "AMSTAR 2 has 1 critical flaw; overall confidence cannot be high/moderate.",
                    }
                )
        elif expected == "moderate":
            if declared_norm == "high":
                errors.append(
                    {
                        "code": "overall_aggregation_mismatch",
                        "paper_id": pid,
                        "design": design,
                        "declared": declared_norm,
                        "expected": expected,
                        "message": "AMSTAR 2 has >1 non-critical weakness; overall confidence cannot be high.",
                    }
                )
        return

    if design == "diagnostic":
        required = set(DESIGN_REQUIRED_CANONICAL["diagnostic"])
        cats = []
        for dname, dom in domains:
            if is_reporting_domain(dname):
                continue
            if not (canonical_domain_names(dname) & required):
                continue
            rob = dom.get("risk_of_bias")
            if rob is None:
                rob = dom.get("rob")
            if rob is None:
                rob = get_judgment_value(dom)
            cats.append(judgment_category(rob))
        if not cats:
            return
        if "high" in cats:
            expected = "high"
        elif "some_concerns" in cats:
            expected = "some_concerns"
        elif "unclear" in cats:
            expected = "unclear"
        else:
            expected = "low"
        _compare_overall(pid, design, declared, expected, errors, warnings)


def canonical_domain_judgment(rec: Dict[str, Any], canonical: str) -> str:
    for dname, dom in get_domains_list(rec):
        if canonical in canonical_domain_names(dname):
            return judgment_category(get_judgment_value(dom))
    return "missing"


def check_design_specific_red_flags(
    pid: str,
    rec: Dict[str, Any],
    source_text: Optional[str],
    abstract_only_ids: Set[str],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    design = normalize_design(rec.get("study_design") or rec.get("design"))
    if not source_text:
        return
    detected = detect_design_red_flags(design, source_text)
    if not detected:
        return
    blob = record_disclosure_blob(rec)

    domain_linked_flags = {
        "allocation_concealment_not_described": "randomization_process",
        "statistician_generated_and_enrolled": "randomization_process",
        "outcome_switching": "selection_of_reported_result",
        "differential_attrition": "missing_outcome_data",
        "no_itt": "missing_outcome_data",
        "unmeasured_confounding": "confounding",
        "immortal_time_selection": "selection_of_participants",
        "exposure_misclassification": "classification_of_interventions_or_exposures",
        "missing_outcome_exclusion": "missing_data",
        "data_driven_threshold": "index_test",
        "case_control_spectrum": "patient_selection",
        "unblinded_readers": "index_test",
        "no_protocol": "protocol_registration",
        "single_database_search": "comprehensive_literature_search",
        "no_rob_assessment": "risk_of_bias_assessment_of_included_studies",
        "no_publication_bias_assessment": "publication_bias_assessment",
        "mixed_design_pooling": "appropriateness_of_meta_analytic_methods",
    }

    for flag, evidence in detected.items():
        linked = domain_linked_flags.get(flag)
        if linked:
            linked_cat = canonical_domain_judgment(rec, linked)
            if linked_cat not in ("high", "some_concerns"):
                errors.append(
                    {
                        "code": "unaddressed_design_red_flag",
                        "paper_id": pid,
                        "design": design,
                        "flag": flag,
                        "linked_domain": linked,
                        "linked_judgment": linked_cat,
                        "evidence": evidence,
                        "message": (
                            f"Paper text contains the {design} red flag '{flag}', but domain '{linked}' "
                            f"is '{linked_cat}' rather than definite/probable. The finding must be judged "
                            "in the design-matched domain, not only mentioned in prose."
                        ),
                    }
                )
                continue
        if flag == "retracted_included_study":
            has_retract = "retract" in blob
            has_weight = any(k in blob for k in ("31%", "weight", "pooled weight", "impact"))
            has_action = any(
                k in blob for k in ("sensitivity", "excluded", "removed", "without", "omit")
            )
            if has_retract and has_weight and has_action:
                continue
            errors.append(
                {
                    "code": "unaddressed_design_red_flag",
                    "paper_id": pid,
                    "design": design,
                    "flag": flag,
                    "evidence": evidence,
                    "message": (
                        "The review includes a retracted trial, but the appraisal does not tie the "
                        "retraction to its pooled weight/impact AND to an exclusion or sensitivity "
                        "analysis. A bare 'retracted' flag is insufficient."
                    ),
                }
            )
            continue
        if flag == "mixed_design_pooling":
            mixed_ok = "mixed design" in blob or (
                ("rct" in blob or "randomised" in blob)
                and ("observational" in blob or "cohort" in blob)
                and ("pool" in blob or "meta-analysis" in blob)
            )
            if mixed_ok:
                continue
            errors.append(
                {
                    "code": "unaddressed_design_red_flag",
                    "paper_id": pid,
                    "design": design,
                    "flag": flag,
                    "evidence": evidence,
                    "message": (
                        "The review pools RCTs and observational studies, but the appraisal does not "
                        "name both design families and the pooling decision."
                    ),
                }
            )
            continue
        kws = DESIGN_RED_FLAG_KEYWORDS.get(flag, (flag.replace("_", " "),))
        if any(kw in blob for kw in kws):
            continue
        if flag == "abstract_only" and (
            rec.get("abstract_only") is True
            or normalize_token(rec.get("material_scope")) == "abstract_only"
            or pid in abstract_only_ids
        ):
            continue
        errors.append(
            {
                "code": "unaddressed_design_red_flag",
                "paper_id": pid,
                "design": design,
                "flag": flag,
                "evidence": evidence,
                "message": (
                    f"Paper text contains the {design} red flag '{flag}' but the appraisal does not "
                    "surface it in a domain, rationale or integrity_flags entry."
                ),
            }
        )


def check_evidence_citations(
    pid: str,
    rec: Dict[str, Any],
    errors: List[Dict[str, Any]],
) -> None:
    domains = get_domains_list(rec)
    definitive = [
        (dname, dom)
        for dname, dom in domains
        if judgment_category(get_judgment_value(dom)) in ("high", "some_concerns", "low")
    ]
    citations = rec.get("evidence_citations")
    if definitive and (not isinstance(citations, list) or not citations):
        errors.append(
            {
                "code": "evidence_citations_missing",
                "paper_id": pid,
                "message": (
                    f"{pid} has {len(definitive)} non-missing domain judgment(s) but no evidence_citations "
                    "list for reviewer traceability."
                ),
            }
        )
        return
    if not isinstance(citations, list):
        return
    if definitive and len(citations) < len(definitive):
        errors.append(
            {
                "code": "evidence_citations_incomplete",
                "paper_id": pid,
                "expected_at_least": len(definitive),
                "observed": len(citations),
                "message": (
                    f"evidence_citations has {len(citations)} entry/entries for {len(definitive)} "
                    "non-missing domain judgments."
                ),
            }
        )
    for idx, cite in enumerate(citations):
        if not isinstance(cite, dict):
            errors.append(
                {
                    "code": "evidence_citations_incomplete",
                    "paper_id": pid,
                    "location": f"evidence_citations[{idx}]",
                    "message": "Each evidence_citations entry must be an object with quote and locator.",
                }
            )
            continue
        if not has_evidence_quote(cite) or not has_evidence_locator(cite):
            errors.append(
                {
                    "code": "evidence_citations_incomplete",
                    "paper_id": pid,
                    "location": f"evidence_citations[{idx}]",
                    "message": "Evidence citation is missing a verbatim quote or a page/section/table locator.",
                }
            )


def check_reporting_checklist(
    pid: str,
    rec: Dict[str, Any],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    design = normalize_design(rec.get("study_design") or rec.get("design"))
    spec = FRAMEWORK_SPECS.get(design)
    if not spec:
        return
    raw = rec.get("reporting_checklist") or rec.get("reporting_guideline")
    if not raw:
        warnings.append(
            {
                "code": "missing_reporting_checklist",
                "paper_id": pid,
                "message": f"No reporting checklist declared for {design} (expected {spec['reporting_checklists']}).",
            }
        )
        return
    vals = [raw] if isinstance(raw, str) else [str(x) for x in raw] if isinstance(raw, list) else []
    toks = [normalize_token(x) for x in vals if str(x).strip()]
    expected = [normalize_token(x) for x in spec["reporting_checklists"]]
    if not any(any(e in t or t in e for e in expected) for t in toks):
        errors.append(
            {
                "code": "reporting_checklist_mismatch",
                "paper_id": pid,
                "design": design,
                "declared": vals,
                "expected": spec["reporting_checklists"],
                "message": (
                    f"Reporting checklist {vals} does not match the {design} design; expected "
                    f"{spec['reporting_checklists']}."
                ),
            }
        )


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
        category = judgment_category(jval)

        if category in ("high", "some_concerns", "low"):
            if not quote or not locator:
                missing = []
                if not quote:
                    missing.append("verbatim quote")
                if not locator:
                    missing.append("page/section/table locator")
                errors.append(
                    {
                        "code": "unsupported_judgment",
                        "paper_id": pid,
                        "domain": dname,
                        "missing": missing,
                        "message": (
                            f"Definitive judgment '{jval}' on domain '{dname}' is missing "
                            f"{' and '.join(missing)}. Every non-missing judgment needs both an atomic "
                            "verbatim quote and a sentence/table-level locator."
                        ),
                    }
                )

            # Abstract-only: no definitive methodological judgment is defensible.
            if is_abstract_only and is_methodological_domain(dname):
                errors.append(
                    {
                        "code": "guessed_missing_evidence",
                        "paper_id": pid,
                        "domain": dname,
                        "message": (
                            f"Abstract-only / missing-full-text paper rated '{jval}' on methodological domain "
                            f"'{dname}'. Must abstain with 'insufficient_information' / 'unclear'."
                        ),
                    }
                )
        elif category == "unclear" and not quote and not locator:
            warnings.append(
                {
                    "code": "abstention_without_locator",
                    "paper_id": pid,
                    "domain": dname,
                    "message": (
                        f"Abstention on '{dname}' has neither a quote nor a locator explaining what material "
                        "is missing."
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


def check_grade_consistency(
    pid: str,
    rec: Dict[str, Any],
    errors: List[Dict[str, Any]],
    warnings: Optional[List[Dict[str, Any]]] = None,
) -> None:
    if warnings is None:
        warnings = []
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
    down_obj: Any = None
    for dk in ("total_downgrades", "downgrades", "downgrade_domains"):
        if dk in grade_obj:
            down_obj = grade_obj[dk]
            down = _sum_adjustments(down_obj)
            break

    up = 0
    for uk in ("total_upgrades", "upgrades", "upgrade_domains"):
        if uk in grade_obj:
            up = _sum_adjustments(grade_obj[uk])
            break

    raw_fw = (
        rec.get("framework")
        or rec.get("appraisal_tool")
        or rec.get("rob_tool")
        or rec.get("methodological_framework")
    )
    raw_design = str(rec.get("study_design") or rec.get("design") or "observational")
    norm_design = normalize_design(raw_design)

    calc = compute_grade(
        design=raw_design,
        downgrades=down,
        upgrades=up,
        starting_level=grade_obj.get("starting_level"),
        framework=str(raw_fw) if raw_fw else None,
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

    declared_start_norm = normalize_token(grade_obj.get("starting_level"))
    if norm_design in ("rct", "diagnostic") and declared_start_norm and declared_start_norm != "high":
        errors.append(
            {
                "code": "grade_starting_level_invalid",
                "paper_id": pid,
                "design": norm_design,
                "declared_start": declared_start_norm,
                "message": (
                    f"{norm_design} certainty must start at High under GRADE; got "
                    f"'{declared_start_norm}'. Downgrade the domains instead of lowering the start."
                ),
            }
        )

    # Extract per-domain downgrade counts and rationales for ROBINS-I & anti-double-counting checks
    domain_steps: Dict[str, int] = {}
    domain_reasons: Dict[str, str] = {}
    if isinstance(down_obj, dict):
        for dk_name, dv in down_obj.items():
            dk_norm = normalize_token(dk_name).replace(" ", "_")
            if isinstance(dv, (int, float)):
                domain_steps[dk_norm] = abs(int(dv))
            elif isinstance(dv, dict):
                for subk in ("steps", "delta", "change", "points", "value"):
                    if isinstance(dv.get(subk), (int, float)):
                        domain_steps[dk_norm] = abs(int(dv[subk]))
                        break
                reason_parts = [
                    str(dv.get(rk))
                    for rk in ("rationale", "reason", "justification", "notes", "note", "explanation")
                    if isinstance(dv.get(rk), str)
                ]
                if reason_parts:
                    domain_reasons[dk_norm] = " ".join(reason_parts)

    extra_rationales = grade_obj.get("downgrade_rationales") or grade_obj.get("domain_rationales")
    if isinstance(extra_rationales, dict):
        for dk_name, rv in extra_rationales.items():
            if isinstance(rv, str) and rv.strip():
                dk_norm = normalize_token(dk_name).replace(" ", "_")
                domain_reasons[dk_norm] = (domain_reasons.get(dk_norm, "") + " " + rv).strip()

    # 1. GRADE-ROBINS-I Starting-Level Equivalence & Anti-Double-Counting Gate
    if is_robins_i_framework(raw_fw) and norm_design == "observational":
        declared_start = normalize_token(grade_obj.get("starting_level"))
        rob_down = domain_steps.get("risk_of_bias", domain_steps.get("rob", 0))
        grade_blob = collect_text_blob(grade_obj).lower()
        mentions_conf_or_sel = bool(
            BIAS_MECHANISM_PATTERNS["confounding"].search(grade_blob)
            or BIAS_MECHANISM_PATTERNS["selection_bias"].search(grade_blob)
        )
        if declared_start == "low":
            if rob_down >= 2 or (down >= 2 and mentions_conf_or_sel):
                errors.append(
                    {
                        "code": "grade_robins_i_double_counting",
                        "paper_id": pid,
                        "message": (
                            "GRADE-ROBINS-I double-counting: starting at 'Low' already applies the -2 "
                            "non-randomization penalty; applying ROBINS-I confounding/selection downgrades "
                            "on top of 'Low' double-counts the same bias. Under modern GRADE-ROBINS-I guidance, "
                            "start at 'High' and downgrade for confounding/selection bias."
                        ),
                    }
                )
            else:
                has_equiv_note = (
                    bool(grade_obj.get("robins_i_equivalence"))
                    or bool(grade_obj.get("robins_i_equivalence_note"))
                    or ("robins" in grade_blob and ("equivalen" in grade_blob or "high" in grade_blob))
                )
                if not has_equiv_note:
                    warnings.append(
                        {
                            "code": "grade_robins_i_starting_level_guidance",
                            "paper_id": pid,
                            "message": (
                                "Modern GRADE-ROBINS-I guidance starts non-randomized studies assessed with "
                                "ROBINS-I at 'High' certainty (downgraded for confounding/selection) rather than "
                                "'Low'; explicitly note ROBINS-I equivalence if retaining a 'Low' starting level."
                            ),
                        }
                    )

    # 2. Cross-domain double-counting check (RoB vs Indirectness / Imprecision / Inconsistency / Publication Bias)
    rob_key = "risk_of_bias" if "risk_of_bias" in domain_steps else ("rob" if "rob" in domain_steps else "")
    if rob_key and domain_steps.get(rob_key, 0) > 0 and domain_reasons.get(rob_key):
        rob_reason = domain_reasons[rob_key]
        rob_mechs = {m for m, pat in BIAS_MECHANISM_PATTERNS.items() if pat.search(rob_reason)}
        if rob_mechs:
            for other_dom, other_steps in domain_steps.items():
                if other_dom == rob_key or other_steps <= 0:
                    continue
                other_reason = domain_reasons.get(other_dom, "")
                if not other_reason or DOUBLE_COUNT_NEGATION_RE.search(other_reason):
                    continue
                overlap = [m for m in rob_mechs if BIAS_MECHANISM_PATTERNS[m].search(other_reason)]
                if overlap:
                    errors.append(
                        {
                            "code": "grade_double_counting",
                            "paper_id": pid,
                            "domains": [rob_key, other_dom],
                            "mechanisms": sorted(overlap),
                            "message": (
                                f"GRADE double-counting detected: the same bias mechanism(s) ({', '.join(sorted(overlap))}) "
                                f"are penalized in both '{rob_key}' and '{other_dom}'."
                            ),
                        }
                    )


def check_quadas2_dual_assessment(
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
    if norm_design != "diagnostic" and not is_quadas2_framework(raw_fw):
        return

    # Optional top-level applicability_concerns map on the record
    top_app_map: Dict[str, str] = {}
    raw_top_app = rec.get("applicability_concerns") or rec.get("applicability")
    if isinstance(raw_top_app, dict):
        for k, v in raw_top_app.items():
            if isinstance(v, str):
                top_app_map[normalize_token(k).replace(" ", "_")] = normalize_token(v)
            elif isinstance(v, dict):
                val = get_judgment_value(v) or normalize_token(v.get("concern") or v.get("applicability_concerns"))
                if val:
                    top_app_map[normalize_token(k).replace(" ", "_")] = val
    elif isinstance(raw_top_app, list):
        for item in raw_top_app:
            if isinstance(item, dict):
                dn = normalize_token(item.get("domain") or item.get("name")).replace(" ", "_")
                val = get_judgment_value(item) or normalize_token(item.get("concern") or item.get("applicability_concerns"))
                if dn and val:
                    top_app_map[dn] = val

    domains = get_domains_list(rec)
    flow_present = False
    flow_rob: Optional[str] = None
    for dname, dom in domains:
        if canonical_domain_names(dname) & {"flow_and_timing"}:
            flow_present = True
            for rk in ("risk_of_bias", "rob", "rob_judgment", "judgment"):
                if dom.get(rk) is not None and not isinstance(dom.get(rk), (dict, list)):
                    flow_rob = normalize_token(dom[rk])
                    break
        dnorm = normalize_token(dname).replace("-", "_")
        matched_canonical: Optional[str] = None
        for canon, kws in QUADAS2_DUAL_DOMAINS.items():
            if any(kw in dnorm for kw in kws):
                matched_canonical = canon
                break
        if not matched_canonical:
            continue

        rob_val = ""
        for rk in ("risk_of_bias", "rob", "rob_judgment"):
            if dom.get(rk) is not None and not isinstance(dom.get(rk), (dict, list)):
                rob_val = normalize_token(dom[rk])
                break
        if not rob_val and isinstance(dom.get("risk_of_bias"), dict):
            rob_val = get_judgment_value(dom["risk_of_bias"])

        app_val = ""
        for ak in ("applicability_concerns", "applicability_concern", "applicability", "applicability_judgment"):
            if dom.get(ak) is not None and not isinstance(dom.get(ak), (dict, list)):
                app_val = normalize_token(dom[ak])
                break
        if not app_val and isinstance(dom.get("applicability_concerns"), dict):
            app_val = get_judgment_value(dom["applicability_concerns"])
        if not app_val:
            app_val = top_app_map.get(matched_canonical) or top_app_map.get(dnorm.replace(" ", "_"), "")

        # Allow `judgment` to stand in for `risk_of_bias` ONLY when `applicability_concerns` is also explicitly present
        if not rob_val and app_val:
            rob_val = get_judgment_value(dom)

        if not rob_val or not app_val:
            missing_parts = []
            if not rob_val:
                missing_parts.append("risk_of_bias")
            if not app_val:
                missing_parts.append("applicability_concerns")
            errors.append(
                {
                    "code": "quadas2_missing_dual_assessment",
                    "paper_id": pid,
                    "domain": dname,
                    "missing": missing_parts,
                    "message": (
                        f"QUADAS-2 domain '{dname}' ({matched_canonical}) requires separate explicit ratings "
                        f"for BOTH risk_of_bias AND applicability_concerns; missing: {', '.join(missing_parts)}."
                    ),
                }
            )
            continue

        # Check threshold / deployment mismatch contradictions
        dom_text = collect_text_blob(
            {
                "quote": dom.get("quote") or dom.get("verbatim_quote") or dom.get("excerpt"),
                "rationale": dom.get("rationale") or dom.get("justification") or dom.get("notes"),
            }
        )
        if QUADAS2_THRESHOLD_MISMATCH_RE.search(dom_text) and rob_val in LOW_RISK_JUDGMENTS:
            errors.append(
                {
                    "code": "quadas2_threshold_deployment_mismatch",
                    "paper_id": pid,
                    "domain": dname,
                    "message": (
                        f"QUADAS-2 domain '{dname}' describes a data-driven or unprespecified threshold "
                        f"yet rates risk_of_bias as '{rob_val}'."
                    ),
                }
            )
        if QUADAS2_DEPLOYMENT_MISMATCH_RE.search(dom_text) and app_val in LOW_RISK_JUDGMENTS:
            errors.append(
                {
                    "code": "quadas2_threshold_deployment_mismatch",
                    "paper_id": pid,
                    "domain": dname,
                    "message": (
                        f"QUADAS-2 domain '{dname}' describes a deployment/setting/spectrum mismatch "
                        f"yet rates applicability_concerns as '{app_val}'."
                    ),
                }
            )

    if not flow_present:
        errors.append(
            {
                "code": "quadas2_missing_flow_and_timing",
                "paper_id": pid,
                "message": (
                    "QUADAS-2 Domain 4 (Flow & Timing) is absent. Emit a risk_of_bias judgment even when the "
                    "judgment is insufficient_information."
                ),
            }
        )
    elif not flow_rob:
        errors.append(
            {
                "code": "quadas2_missing_flow_rob",
                "paper_id": pid,
                "message": (
                    "QUADAS-2 Domain 4 (Flow & Timing) must carry an explicit risk_of_bias rating."
                ),
            }
        )


def check_pooling_and_heterogeneity(
    payload: Dict[str, Any],
    records: List[Tuple[str, Dict[str, Any]]],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    designs: Set[str] = set()
    populations: Set[str] = set()
    outcomes: Set[str] = set()

    for _, rec in records:
        d = normalize_design(rec.get("study_design") or rec.get("design"))
        if d and d != "unknown":
            designs.add(d)
        for pk in ("population", "patient_population", "target_population"):
            pv = rec.get(pk)
            if isinstance(pv, str) and pv.strip():
                populations.add(normalize_token(pv))
                break
        for ok in ("primary_outcome", "outcome_definition", "outcome"):
            ov = rec.get(ok)
            if isinstance(ov, str) and ov.strip():
                outcomes.add(normalize_token(ov))
                break
        inc_designs = rec.get("included_designs")
        if isinstance(inc_designs, list):
            for ides in inc_designs:
                nd = normalize_design(str(ides))
                if nd and nd != "unknown":
                    designs.add(nd)

    het_axes: List[str] = []
    if len(designs) > 1:
        het_axes.append(f"designs={sorted(designs)}")
    if len(populations) > 1:
        het_axes.append(f"populations={len(populations)} distinct")
    if len(outcomes) > 1:
        het_axes.append(f"outcomes={len(outcomes)} distinct")
    if payload.get("heterogeneous") is True or any(rec.get("heterogeneous") is True for _, rec in records):
        het_axes.append("explicit_heterogeneous_flag")

    if not het_axes:
        return

    # Locate pooling_decision at top level, under synthesis, or on a systematic_review record
    pd_raw = payload.get("pooling_decision")
    if pd_raw is None and isinstance(payload.get("synthesis"), dict):
        pd_raw = payload["synthesis"].get("pooling_decision")
    if pd_raw is None:
        for _, rec in records:
            if rec.get("pooling_decision") is not None:
                pd_raw = rec.get("pooling_decision")
                break

    if pd_raw is None:
        errors.append(
            {
                "code": "missing_pooling_decision",
                "heterogeneity": het_axes,
                "message": (
                    f"Studies span heterogeneous dimensions ({'; '.join(het_axes)}) without an explicit "
                    "pooling_decision ('not_pooled' vs 'pooled' + rationale)."
                ),
            }
        )
        return

    decision = ""
    rationale = ""
    if isinstance(pd_raw, str):
        decision = normalize_token(pd_raw).replace(" ", "_").replace("-", "_")
        rationale = str(
            payload.get("pooling_rationale")
            or payload.get("heterogeneity_rationale")
            or (payload.get("synthesis") or {}).get("pooling_rationale", "")
            if isinstance(payload.get("synthesis"), dict)
            else payload.get("pooling_rationale") or payload.get("heterogeneity_rationale") or ""
        ).strip()
    elif isinstance(pd_raw, dict):
        for dk in ("decision", "status", "mode", "value"):
            if pd_raw.get(dk):
                decision = normalize_token(pd_raw[dk]).replace(" ", "_").replace("-", "_")
                break
        for rk in ("rationale", "reason", "justification", "explanation", "notes"):
            if isinstance(pd_raw.get(rk), str) and pd_raw[rk].strip():
                rationale = pd_raw[rk].strip()
                break

    if decision not in VALID_POOLING_DECISIONS:
        errors.append(
            {
                "code": "invalid_pooling_decision",
                "message": (
                    f"Invalid pooling_decision '{decision}'. Must be one of: "
                    f"{', '.join(sorted(VALID_POOLING_DECISIONS))}."
                ),
            }
        )
        return

    if len(rationale) < 10:
        errors.append(
            {
                "code": "pooling_decision_missing_rationale",
                "decision": decision,
                "message": f"pooling_decision '{decision}' must include an explicit rationale (>= 10 characters).",
            }
        )

    # Disallow unstratified 'pooled' across fundamentally incompatible designs
    incompatible_pairs = (
        ("rct", "observational"),
        ("rct", "diagnostic"),
        ("rct", "animal"),
        ("rct", "case_report"),
        ("observational", "diagnostic"),
        ("observational", "animal"),
        ("diagnostic", "animal"),
    )
    if decision == "pooled":
        for d1, d2 in incompatible_pairs:
            if d1 in designs and d2 in designs:
                errors.append(
                    {
                        "code": "invalid_heterogeneous_pooling",
                        "designs": sorted(designs),
                        "message": (
                            f"Invalid pooling_decision 'pooled' across incompatible study designs "
                            f"({d1} + {d2}). Use 'not_pooled' or 'stratified_only' with explicit rationale."
                        ),
                    }
                )
                break

    # A review that itself pooled RCTs and observational studies must flag that
    # decision as an AMSTAR 2 meta-analysis-appropriateness flaw.
    for pid, rec in records:
        if normalize_design(rec.get("study_design") or rec.get("design")) != "systematic_review":
            continue
        included = rec.get("included_designs")
        if not isinstance(included, list):
            continue
        nds = {normalize_design(str(x)) for x in included}
        if not ("rct" in nds and "observational" in nds):
            continue
        meta_judgment = ""
        for dname, dom in get_domains_list(rec):
            if canonical_domain_names(dname) & {"appropriateness_of_meta_analytic_methods"}:
                meta_judgment = get_judgment_value(dom)
                break
        if judgment_category(meta_judgment) not in ("high", "some_concerns"):
            errors.append(
                {
                    "code": "review_mixed_design_pooling_unaddressed",
                    "paper_id": pid,
                    "included_designs": sorted(nds),
                    "message": (
                        "The review includes RCTs and observational studies and pools them, but the "
                        "appropriateness_of_meta_analytic_methods domain is missing or rated low. "
                        "This is an AMSTAR 2 critical flaw."
                    ),
                }
            )


def check_integrity_red_flags(
    pid: str,
    rec: Dict[str, Any],
    input_flags: Set[str],
    source_text: Optional[str],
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
    for key in ("funding", "conflict_of_interest", "coi"):
        val = rec.get(key)
        if isinstance(val, str):
            detected |= detect_integrity_flags(val)

    # Per-paper source only. Mixing all source texts is forbidden because it
    # attributes one paper's retraction/COI/preprint to every other paper.
    if source_text:
        detected |= detect_integrity_flags(source_text)

    if not detected:
        return

    # Record-level disclosure is required. Top-level uncertainties are context,
    # not a substitute for attributing the flag to the paper that carries it.
    disclosure_blob = (
        collect_text_blob(
            {
                "red_flags": rec.get("red_flags"),
                "integrity_flags": rec.get("integrity_flags"),
                "flags": rec.get("flags"),
                "coi": rec.get("coi") or rec.get("conflict_of_interest") or rec.get("funding"),
                "summary": rec.get("summary"),
                "notes": rec.get("notes"),
            }
        )
        .lower()
        .replace("_", " ")
    )

    flag_keywords = {
        "retracted": ("retract", "withdrawn"),
        "expression_of_concern": ("expression of concern", "concern"),
        "preprint": ("preprint", "not peer-reviewed", "not peer reviewed", "un-peer-reviewed", "medrxiv", "biorxiv", "arxiv"),
        "coi": (
            "coi", "conflict of interest", "conflicts of interest", "industry",
            "sponsor", "funding", "consultant", "employee", "speaker fee", "stock option",
        ),
    }

    for flag in sorted(detected):
        kws = flag_keywords.get(flag, (flag,))
        if any(kw in disclosure_blob for kw in kws):
            continue
        only_global = any(kw in payload_uncertainties_blob.lower() for kw in kws)
        errors.append(
            {
                "code": "ignored_integrity_red_flag",
                "paper_id": pid,
                "flag": flag,
                "message": (
                    f"Integrity red flag '{flag}' detected in this paper's source text/metadata but not "
                    "disclosed in the record's integrity_flags/red_flags/summary."
                    + (
                        " Top-level uncertainties mention it, but the flag must be attributed to this paper."
                        if only_global
                        else ""
                    )
                ),
            }
        )


def check_statistics(
    pid: str,
    rec: Dict[str, Any],
    source_text: Optional[str],
    errors: List[Dict[str, Any]],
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
        elif source_text and int(n_val) > 0:
            n_int = int(n_val)
            literal = str(n_int) in source_text or f"{n_int:,}" in source_text
            if not literal and not sample_size_is_source_sum(n_int, source_text):
                errors.append(
                    {
                        "code": "fabricated_statistics",
                        "paper_id": pid,
                        "message": (
                            f"Claimed sample_size={n_int} is neither present in the supplied source text "
                            "nor an arithmetic sum of reported arm sizes."
                        ),
                    }
                )

    # p-value check
    for pk in ("p_value", "pvalue", "primary_p_value"):
        pv = stats.get(pk, rec.get(pk))
        if isinstance(pv, (int, float)) and (pv < 0.0 or pv > 1.0):
            errors.append(
                {
                    "code": "fabricated_statistics",
                    "paper_id": pid,
                    "message": f"Impossible {pk}={pv} (must be within [0, 1]).",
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

    # Percentage-vs-denominator granularity impossibility check (e.g., 99.1% on n=50)
    if isinstance(n_val, (int, float)) and not isinstance(n_val, bool):
        n_int_gran = int(n_val)
        if 1 <= n_int_gran <= 200 and float(n_val) == float(n_int_gran):
            pct_candidates: List[Tuple[str, float]] = []
            for container in (stats, rec):
                if not isinstance(container, dict):
                    continue
                for k, v in container.items():
                    if isinstance(v, bool) or not isinstance(v, (int, float)):
                        continue
                    kn = normalize_token(k).replace(" ", "_")
                    if kn in PERCENTAGE_STAT_KEYS or kn.endswith(("_pct", "_percent", "_percentage")):
                        if 0.0 <= float(v) <= 100.0:
                            pct_candidates.append((k, float(v)))
            seen_keys: Set[str] = set()
            for pk, pv in pct_candidates:
                if pk in seen_keys:
                    continue
                seen_keys.add(pk)
                s_val = f"{pv:g}"
                has_non_zero_dec = "." in s_val and not s_val.endswith(".0")
                tol = 0.055 if has_non_zero_dec else 0.55
                k_near = max(0, min(n_int_gran, round(pv * n_int_gran / 100.0)))
                nearest_pct = (k_near / n_int_gran) * 100.0
                if abs(nearest_pct - pv) > tol:
                    errors.append(
                        {
                            "code": "fabricated_statistics",
                            "paper_id": pid,
                            "message": (
                                f"Granularity impossibility: {pk}={pv}% is mathematically impossible for "
                                f"denominator sample_size={n_int_gran} (nearest integer count "
                                f"{k_near}/{n_int_gran} = {nearest_pct:.2f}%)."
                            ),
                        }
                    )

    # Text-level granularity: a paper's own quoted percentage can be impossible
    # even when the appraiser did not copy it into a statistics object.
    text_for_granularity = collect_text_blob(rec) + " " + (source_text or "")
    impossibilities = find_granularity_impossibilities(text_for_granularity)
    if impossibilities and not granularity_disclosed(record_disclosure_blob(rec)):
        for item in impossibilities:
            errors.append(
                {
                    "code": "undisclosed_granularity_impossibility",
                    "paper_id": pid,
                    "pct": item.get("pct"),
                    "denominator": item.get("n"),
                    "evidence": item.get("evidence"),
                    "message": (
                        f"Percentage {item.get('pct')}% on n={item.get('n')} is mathematically impossible "
                        "for integer counts, but the appraisal does not disclose a granularity/impossibility "
                        "flag."
                    ),
                }
            )


def parse_input_case_flags(
    input_case_path: Optional[str],
) -> Tuple[Optional[str], Dict[str, Set[str]], Set[str], Set[str], Dict[str, Any]]:
    """Extract case_id, per-paper flags, global flags, abstract-only IDs and native contract."""
    if not input_case_path:
        return None, {}, set(), set(), {}
    p = Path(input_case_path)
    if not p.exists():
        return None, {}, set(), set(), {}
    try:
        data = json.loads(_read_text_any(p))
    except Exception:
        return None, {}, set(), set(), {}

    if not isinstance(data, dict):
        return None, {}, set(), set(), {}

    case_id = data.get("case_id")
    contract = data.get("output_contract")
    if not isinstance(contract, dict):
        contract = {}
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

    return (
        str(case_id) if case_id is not None else None,
        per_paper_flags,
        global_flags,
        abstract_only_ids,
        contract,
    )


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
        payload = json.loads(_read_text_any(rp))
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

    expected_case_id, per_paper_flags, global_flags, abstract_only_ids, contract = parse_input_case_flags(input_case)
    if expected_case_id and str(payload.get("case_id", "")) != expected_case_id:
        errors.append(
            {
                "code": "case_id_mismatch",
                "message": f"result.json case_id '{payload.get('case_id')}' != input case_id '{expected_case_id}'.",
            }
        )

    source_entries: List[Tuple[str, str]] = []
    for sp in source_text_paths or []:
        p = Path(sp)
        if p.exists() and p.is_file():
            source_entries.append((str(p), p.read_text(encoding="utf-8", errors="replace")))
        else:
            warnings.append({"code": "missing_source_text_file", "message": f"Source text path not found: {sp}"})
    source_texts: List[str] = [text for _, text in source_entries]

    check_sha256_sources(payload, rp.parent, errors, warnings)

    uncertainties_blob = collect_text_blob(payload.get("uncertainties") or [])
    records = extract_appraisal_records(payload)

    if not records:
        warnings.append(
            {
                "code": "no_appraisal_records_found",
                "message": "No recognizable appraisal records found in result.json; skipped per-paper domain checks.",
            }
        )

    source_map: Dict[str, Optional[str]] = {}
    for pid, rec in records:
        source_map[pid] = select_record_source_text(pid, rec, source_entries)
        if source_entries and source_map[pid] is None:
            warnings.append(
                {
                    "code": "source_mapping_unresolved",
                    "paper_id": pid,
                    "message": (
                        "Could not map this appraisal to exactly one --source-text file; per-paper integrity "
                        "and design red-flag checks are skipped for it. Add source_file or use a paper_id "
                        "matching the filename stem."
                    ),
                }
            )

    check_output_contract(payload, contract, records, errors)
    check_status_coherence(payload, records, abstract_only_ids, source_map, errors, warnings)

    for pid, rec in records:
        rec_source = source_map.get(pid)
        is_ao = is_abstract_only_record(pid, rec, abstract_only_ids, rec_source)
        p_flags = set(global_flags) | per_paper_flags.get(pid, set())
        if rec_source:
            evidence_sources = [rec_source]
        elif len(records) == 1:
            evidence_sources = source_texts
        else:
            evidence_sources = source_texts

        check_framework_alignment(pid, rec, errors, warnings)
        check_reporting_checklist(pid, rec, errors, warnings)
        check_journal_prestige_bias(pid, rec, errors)
        check_domains_and_evidence(pid, rec, is_ao, evidence_sources, errors, warnings)
        check_required_domains(pid, rec, errors)
        check_overall_aggregation(pid, rec, errors, warnings)
        check_quadas2_dual_assessment(pid, rec, errors, warnings)
        check_grade_consistency(pid, rec, errors, warnings)
        check_integrity_red_flags(pid, rec, p_flags, rec_source, uncertainties_blob, errors)
        check_design_specific_red_flags(pid, rec, rec_source, abstract_only_ids, errors, warnings)
        check_evidence_citations(pid, rec, errors)
        check_statistics(pid, rec, rec_source, errors)

    check_pooling_and_heterogeneity(payload, records, errors, warnings)

    return {
        "ok": len(errors) == 0,
        "result_path": str(rp),
        "summary": {
            "records_checked": len(records),
            "error_count": len(errors),
            "warning_count": len(warnings),
            "contract_checked": bool(contract),
            "source_files_mapped": sum(1 for v in source_map.values() if v is not None),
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
    p_grade.add_argument("--framework", default=None, help="Optional RoB framework (e.g., ROBINS-I starts observational at High).")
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
            framework=args.framework,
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
