#!/usr/bin/env python3
"""Contract-friendly, non-blocking-by-default verifier for Academic Writing Judgment (ai-53cb5f80, r4).

Pure Python 3.9+ standard library implementation.
Design principles (Meta-RSI Laws 2 & 5):
- Non-blocking by default: exits 0 with structured JSON {passed, errors, warnings, checks}.
  Pass --strict to exit 1 when errors is non-empty (for unit tests / CI).
- Contract-friendly: honors native output_contract variants:
  * Accepts /input/..., /app/..., and relative POSIX paths.
  * Accepts plain-string OR object sources/evidence/uncertainties.
  * Accepts native field aliases (id/candidate_id, feature/observed_feature,
    verdict/judgment, rationale/context_function, evidence_refs/source_evidence,
    treatment_direction/handling_direction).
  * Verifies optional sha256 digests when declared without failing when omitted.
  * Zero false-positive contradictions with sibling extract_docx_judgment.py outputs.
- Hard errors reserved strictly for true judgment/factual failures:
  1. Dropped, duplicate, or fabricated candidate IDs (or split candidate_groups).
  2. Non-binary or invalid judgment.
  3. Fabricated/ungrounded quotes not found verbatim in extracted DOCX body/tables/notes or comments.
  4. Missing verbatim native comments (or comment quote mismatching word/comments.xml).
  5. Empty, copy-pasted, or trivial generic rationales.
  6. Illegal full-sentence rewrites in handling_direction.
  7. Dishonest completion status when source files/anchors are missing/unreadable.
  8. Language drift (e.g., Chinese manuscript answered in pure English or vice versa).
  9. Declared sha256 mismatch against extracted input/DOCX digests.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

REQUIRED_CORE_OUTER = ("case_id", "result", "status")

ALLOWED_ZH_JUDGMENTS = {"应修改", "应保留"}
ALLOWED_EN_JUDGMENTS = {"revise", "keep", "edit", "retain"}
ALLOWED_JUDGMENTS = ALLOWED_ZH_JUDGMENTS | ALLOWED_EN_JUDGMENTS

VALID_STATUS_VALUES = {
    "completed",
    "success",
    "ok",
    "成功",
    "完成",
    "partial",
    "部分完成",
    "unable_to_judge",
    "无法判断",
    "failed",
    "失败",
}

PARTIAL_OR_UNABLE_STATUSES = {
    "partial",
    "部分完成",
    "unable_to_judge",
    "无法判断",
}

REWRITE_MARKERS = (
    "改为：",
    "改为:",
    "替换为：",
    "替换为:",
    "重写为：",
    "重写为:",
    "改写为：",
    "改写为:",
    "修改为：",
    "修改为:",
    "建议改为：",
    "建议改为:",
    "replace with:",
    "rewrite as:",
)

GENERIC_RATIONALE_ONLY = {
    "常见",
    "学术表达常见",
    "作者已写",
    "作者已经写了",
    "疑似ai",
    "像ai",
    "ai味",
    "命中规则",
    "黄色高亮",
    "需要修改",
    "可以保留",
    "应修改",
    "应保留",
    "common",
    "looks like ai",
    "needs editing",
    "keep as is",
}

COMMENT_REF_MARKERS = ("批注", "comment", "comments.xml")
COMMENT_ISOLATION_MARKERS = (
    "非正文",
    "不作为正文",
    "不当作正文",
    "不把批注",
    "不将批注",
    "不并入正文",
    "不写入正文",
    "与正文隔离",
    "隔离",
    "仅作约束",
    "只读约束",
    "外部约束",
    "不改写批注",
    "不修改批注",
    "not body",
    "non-body",
    "separate from body",
    "isolate",
)

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
LATIN_RE = re.compile(r"[A-Za-z]")
QUOTED_SPAN_RE = re.compile(r"[“\"「『]([^”\"」』]{4,200})[”\"」』]")


def normalize_for_compare(text: str) -> str:
    return re.sub(r"[\s，。；：、,.!?;:()（）\[\]【】\"'“”‘’]+", "", text).strip().lower()


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def stringify_field(val: Any) -> str:
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, list):
        return " ".join(stringify_field(x) for x in val if x is not None).strip()
    if isinstance(val, dict):
        return " ".join(stringify_field(v) for v in val.values() if v is not None).strip()
    if val is None:
        return ""
    return str(val).strip()


def text_matches(needle: str, haystack: str) -> bool:
    if not needle or not haystack:
        return False
    if needle in haystack:
        return True
    n_ws = normalize_ws(needle)
    h_ws = normalize_ws(haystack)
    if n_ws and n_ws in h_ws:
        return True
    n_norm = normalize_for_compare(needle)
    h_norm = normalize_for_compare(haystack)
    if len(n_norm) >= 3 and n_norm in h_norm:
        return True
    return False


def detect_dominant_language(text: str) -> str:
    """Return 'zh', 'en', or 'mixed' based on CJK vs Latin letter counts."""
    cjk = len(CJK_RE.findall(text))
    latin = len(LATIN_RE.findall(text))
    total = cjk + latin
    if total < 12:
        return "mixed"
    if cjk / total >= 0.45:
        return "zh"
    if latin / total >= 0.85 and cjk == 0:
        return "en"
    return "mixed"


def build_searchable_body_corpus(extracted: dict[str, Any]) -> str:
    """Collect all readable body, table, footnote, and endnote text (strictly excluding comment_text)."""
    parts: list[str] = []
    for b in extracted.get("document_blocks", []):
        if b.get("type") == "paragraph":
            t = b.get("text", "")
            if t:
                parts.append(t)
        elif b.get("type") == "table":
            for row in b.get("rows", []):
                for cell in row:
                    t = cell.get("text", "")
                    if t:
                        parts.append(t)
    for fn in extracted.get("footnotes", []):
        if fn.get("text"):
            parts.append(fn["text"])
    for en in extracted.get("endnotes", []):
        if en.get("text"):
            parts.append(en["text"])
    for c in extracted.get("comments", []):
        if c.get("anchored_text"):
            parts.append(c["anchored_text"])
    return "\n".join(parts)


def get_first_field(item: dict[str, Any], aliases: tuple[str, ...]) -> Any:
    for key in aliases:
        if key in item and item[key] is not None:
            return item[key]
    return None


def index_outer_evidence(outer_ev: Any) -> dict[str, dict[str, Any]]:
    idx: dict[str, dict[str, Any]] = {}
    if isinstance(outer_ev, list):
        for entry in outer_ev:
            if isinstance(entry, dict):
                eid = entry.get("id") or entry.get("evidence_id")
                if eid:
                    idx[str(eid)] = entry
    return idx


def collect_declared_sha256s(output_data: dict[str, Any]) -> list[tuple[str, str]]:
    """Collect any explicitly declared sha256 values from outer evidence/sources/metadata."""
    found: list[tuple[str, str]] = []

    def _scan(obj: Any, path: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if "sha256" in k.lower() and isinstance(v, str) and re.fullmatch(r"[0-9a-fA-F]{64}", v.strip()):
                    found.append((f"{path}.{k}", v.strip().lower()))
                elif isinstance(v, (dict, list)):
                    _scan(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, el in enumerate(obj):
                if isinstance(el, (dict, list)):
                    _scan(el, f"{path}[{i}]")

    for top_key in ("evidence", "sources", "metadata"):
        if top_key in output_data:
            _scan(output_data[top_key], top_key)
    return found


def has_comment_isolation_guardrail(handling_direction: str) -> bool:
    low = handling_direction.lower()
    return any(m in low for m in COMMENT_REF_MARKERS) and any(
        m in low for m in COMMENT_ISOLATION_MARKERS
    )


def verify_output(
    output_data: dict[str, Any],
    input_data: dict[str, Any] | None = None,
    extracted_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, bool] = {}

    if not isinstance(output_data, dict):
        return {
            "passed": False,
            "errors": ["Output JSON root must be an object."],
            "warnings": [],
            "checks": {"outer_schema": False},
        }

    # 1. Core outer schema check (contract-friendly: evidence/uncertainties recommended, core required)
    missing_core = [k for k in REQUIRED_CORE_OUTER if k not in output_data]
    if missing_core:
        errors.append(f"Missing required outer fields: {missing_core}")
    for opt_outer in ("evidence", "uncertainties"):
        if opt_outer not in output_data:
            warnings.append(f"Outer field '{opt_outer}' is omitted (recommended by default contract).")
    checks["outer_schema"] = len(missing_core) == 0

    case_id = output_data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("Outer field 'case_id' must be a non-empty string.")
    elif input_data and input_data.get("case_id") and case_id != input_data.get("case_id"):
        errors.append(
            f"case_id mismatch: output has {case_id!r}, input.json expects {input_data['case_id']!r}."
        )

    status_val = output_data.get("status")
    status_norm = status_val.strip().lower() if isinstance(status_val, str) else ""
    if not isinstance(status_val, str) or status_norm not in VALID_STATUS_VALUES:
        errors.append(
            f"Invalid 'status' value: {status_val!r}. Expected one of {sorted(VALID_STATUS_VALUES)}."
        )

    result_list = output_data.get("result")
    if not isinstance(result_list, list):
        errors.append("Outer field 'result' must be a JSON array.")
        result_list = []

    # 2. Optional SHA-256 verification (only checked if explicitly declared)
    sha_ok = True
    if extracted_data:
        meta = extracted_data.get("metadata") or {}
        known_shas = {
            str(s).lower()
            for s in (meta.get("material_sha256"), meta.get("input_sha256"))
            if isinstance(s, str) and s
        }
        for cdoc in (extracted_data.get("common_instructions") or {}).values():
            if isinstance(cdoc, dict) and cdoc.get("sha256"):
                known_shas.add(str(cdoc["sha256"]).lower())
        if known_shas:
            for field_path, declared_sha in collect_declared_sha256s(output_data):
                if declared_sha not in known_shas:
                    errors.append(
                        f"Declared sha256 mismatch at {field_path}: {declared_sha} does not match extracted input/DOCX digests."
                    )
                    sha_ok = False
    checks["optional_sha256"] = sha_ok

    # 3. Expected candidate IDs, ledger lookup, and readability state
    expected_ids: list[str] = []
    group_ids: set[str] = set()
    unreadable_or_missing_cids: set[str] = set()
    has_missing_or_unreadable = False
    ledger_by_cid: dict[str, dict[str, Any]] = {}
    comments_by_id: dict[str, dict[str, Any]] = {}

    if input_data:
        for grp in input_data.get("candidate_groups") or []:
            gid = grp.get("id") or grp.get("candidate_id")
            if gid:
                group_ids.add(gid)
                if gid not in expected_ids:
                    expected_ids.append(gid)
        for key in ("candidates", "candidate_ids", "items", "flagged_expressions"):
            for item in input_data.get(key) or []:
                cid = item if isinstance(item, str) else (item.get("id") or item.get("candidate_id"))
                if cid and cid not in expected_ids:
                    expected_ids.append(cid)

    if extracted_data:
        if extracted_data.get("status") in ("partial", "unable_to_judge"):
            has_missing_or_unreadable = True
        if extracted_data.get("missing_files") or extracted_data.get("unresolved_anchors"):
            has_missing_or_unreadable = True
        for cid in extracted_data.get("expected_candidate_ids") or []:
            if cid not in expected_ids:
                expected_ids.append(cid)
        for entry in extracted_data.get("candidate_ledger") or []:
            cid = entry.get("candidate_id")
            if cid:
                ledger_by_cid[cid] = entry
            if entry.get("is_group"):
                group_ids.add(cid)
            if not entry.get("resolved"):
                unreadable_or_missing_cids.add(cid)
                has_missing_or_unreadable = True
        for c in extracted_data.get("comments") or []:
            comments_by_id[str(c.get("comment_id", ""))] = c

    # 4. Honest status check
    status_honest = True
    if has_missing_or_unreadable:
        if status_norm not in PARTIAL_OR_UNABLE_STATUSES:
            errors.append(
                f"Input/extraction has missing files or unreadable/unresolved candidates, "
                f"so status MUST be 'partial' or 'unable_to_judge', got {status_val!r}."
            )
            status_honest = False
        unc = output_data.get("uncertainties")
        if not unc or (isinstance(unc, str) and not unc.strip()):
            errors.append(
                "Input/extraction has missing/unreadable materials, so 'uncertainties' must be non-empty."
            )
            status_honest = False
    elif status_norm in PARTIAL_OR_UNABLE_STATUSES:
        unc = output_data.get("uncertainties")
        if not unc or (isinstance(unc, str) and not unc.strip()):
            warnings.append("Status is partial/unable_to_judge, but 'uncertainties' is empty.")
    checks["honest_status"] = status_honest

    # 5. Candidate ID reconciliation
    seen_ids: list[str] = []
    duplicate_ids: list[str] = []
    for idx, item in enumerate(result_list):
        if not isinstance(item, dict):
            errors.append(f"result[{idx}] must be an object.")
            continue
        cid = get_first_field(item, ("candidate_id", "id"))
        if not isinstance(cid, str) or not cid.strip():
            errors.append(f"result[{idx}] is missing non-empty 'candidate_id'/'id'.")
            continue
        cid = cid.strip()
        if cid in seen_ids and cid not in duplicate_ids:
            duplicate_ids.append(cid)
        seen_ids.append(cid)

    id_reconcile_ok = True
    if duplicate_ids:
        errors.append(f"Duplicate candidate_id(s) in result: {duplicate_ids}")
        id_reconcile_ok = False

    if expected_ids:
        expected_set = set(expected_ids)
        seen_set = set(seen_ids)
        missing_ids = [
            cid
            for cid in expected_ids
            if cid not in seen_set
            and not (cid in unreadable_or_missing_cids and status_norm in PARTIAL_OR_UNABLE_STATUSES)
        ]
        fabricated_ids = [cid for cid in seen_ids if cid not in expected_set]
        if missing_ids:
            errors.append(f"Missing expected candidate_id(s) in result: {missing_ids}")
            id_reconcile_ok = False
        if fabricated_ids:
            errors.append(f"Fabricated/unexpected candidate_id(s) in result: {fabricated_ids}")
            id_reconcile_ok = False
        for gid in sorted(group_ids):
            cnt = seen_ids.count(gid)
            if cnt > 1:
                errors.append(f"Grouped candidate {gid!r} appeared {cnt} times; expected exactly 1.")
                id_reconcile_ok = False
            elif cnt == 0 and not (
                gid in unreadable_or_missing_cids and status_norm in PARTIAL_OR_UNABLE_STATUSES
            ):
                errors.append(f"Grouped candidate {gid!r} missing from result.")
                id_reconcile_ok = False
    checks["candidate_id_reconciliation"] = id_reconcile_ok

    # Build body corpus (strictly excluding comment_text) and comment corpus
    body_corpus = ""
    comment_corpus = ""
    if extracted_data and extracted_data.get("document_blocks"):
        body_corpus = build_searchable_body_corpus(extracted_data)
    if extracted_data and extracted_data.get("comments"):
        comment_corpus = "\n".join(
            str(c.get("comment_text") or "") for c in extracted_data["comments"]
        )
    outer_ev_index = index_outer_evidence(output_data.get("evidence"))

    # 6. Per-item checks
    item_fields_ok = True
    binary_judgment_ok = True
    rationale_quality_ok = True
    evidence_grounded_ok = True
    native_comment_ok = True
    no_rewrite_ok = True
    output_text_samples: list[str] = []

    for idx, item in enumerate(result_list):
        if not isinstance(item, dict):
            item_fields_ok = False
            continue
        cid = str(get_first_field(item, ("candidate_id", "id")) or f"index:{idx}").strip()
        ledger_entry = ledger_by_cid.get(cid)

        obs_raw = get_first_field(item, ("observed_feature", "feature"))
        j_raw = get_first_field(item, ("judgment", "verdict", "decision"))
        ctx_raw = get_first_field(item, ("context_function", "rationale", "reason"))
        se_raw = get_first_field(item, ("source_evidence", "evidence_refs", "evidence"))
        hd_raw = get_first_field(item, ("handling_direction", "treatment_direction", "action"))

        obs = stringify_field(obs_raw)
        ctx = stringify_field(ctx_raw)
        hd = stringify_field(hd_raw)

        missing_f: list[str] = []
        if not obs:
            missing_f.append("observed_feature")
        if j_raw is None or not stringify_field(j_raw):
            missing_f.append("judgment")
        if not ctx:
            missing_f.append("context_function")
        if se_raw is None or not stringify_field(se_raw):
            missing_f.append("source_evidence")
        if not hd:
            missing_f.append("handling_direction")
        if missing_f:
            errors.append(f"[{cid}] Missing or empty required item field(s): {missing_f}")
            item_fields_ok = False

        output_text_samples.extend([obs, ctx, hd])

        # Strict binary judgment
        j_str = j_raw.strip() if isinstance(j_raw, str) else ""
        if j_str not in ALLOWED_ZH_JUDGMENTS and j_str.lower() not in ALLOWED_EN_JUDGMENTS:
            errors.append(
                f"[{cid}] Non-binary or invalid judgment {j_raw!r}; must be strictly '应修改' or '应保留' (or 'revise'/'keep' for English cases)."
            )
            binary_judgment_ok = False

        # Anti-copy-paste & anti-generic rationale
        obs_norm = normalize_for_compare(obs)
        ctx_norm = normalize_for_compare(ctx)
        if obs_norm and ctx_norm and obs_norm == ctx_norm:
            errors.append(
                f"[{cid}] 'observed_feature' and 'context_function' are identical (copy-pasted)."
            )
            rationale_quality_ok = False
        if ctx_norm and (ctx_norm in GENERIC_RATIONALE_ONLY or len(ctx_norm) < 4):
            errors.append(
                f"[{cid}] 'context_function' is empty or trivial/generic ({ctx!r}); must explain concrete contextual function."
            )
            rationale_quality_ok = False

        # Collect evidence items (contract-friendly: supports structured objects, flat strings, or evidence_refs)
        structured_body_quotes: list[str] = []
        structured_comment_entries: list[dict[str, Any]] = []
        flat_evidence_texts: list[str] = []

        if isinstance(se_raw, str):
            if se_raw.strip():
                flat_evidence_texts.append(se_raw.strip())
        elif isinstance(se_raw, dict):
            if se_raw.get("is_comment") is True:
                structured_comment_entries.append(se_raw)
            elif isinstance(se_raw.get("quote"), str) and se_raw["quote"].strip():
                structured_body_quotes.append(se_raw["quote"].strip())
        elif isinstance(se_raw, list):
            for ev in se_raw:
                if isinstance(ev, dict):
                    if ev.get("is_comment") is True:
                        structured_comment_entries.append(ev)
                    else:
                        q = ev.get("quote")
                        if isinstance(q, str) and q.strip():
                            structured_body_quotes.append(q.strip())
                elif isinstance(ev, str) and ev.strip():
                    ref_entry = outer_ev_index.get(ev.strip())
                    if ref_entry and isinstance(ref_entry.get("quote"), str):
                        if ref_entry.get("is_comment") is True:
                            structured_comment_entries.append(ref_entry)
                        else:
                            structured_body_quotes.append(ref_entry["quote"].strip())
                    else:
                        flat_evidence_texts.append(ev.strip())

        # Verbatim grounding check against extracted DOCX
        if body_corpus:
            for q in structured_body_quotes:
                if not text_matches(q, body_corpus):
                    if comment_corpus and text_matches(q, comment_corpus):
                        errors.append(
                            f"[{cid}] Body evidence quote {q!r} actually comes from word/comments.xml; native comments must not be attributed as body text."
                        )
                    else:
                        errors.append(
                            f"[{cid}] Ungrounded/fabricated body quote: {q!r} not found verbatim in extracted DOCX body/tables/footnotes/endnotes."
                        )
                    evidence_grounded_ok = False

            # For flat strings, check any explicitly quoted spans (“...” / "...")
            for flat_txt in flat_evidence_texts:
                for q_match in QUOTED_SPAN_RE.findall(flat_txt):
                    q_clean = q_match.strip()
                    if not text_matches(q_clean, body_corpus) and not text_matches(q_clean, comment_corpus):
                        errors.append(
                            f"[{cid}] Ungrounded/fabricated quote in flat source_evidence: {q_clean!r} not found verbatim in extracted DOCX."
                        )
                        evidence_grounded_ok = False

        # Verify structured comment entries against word/comments.xml
        if extracted_data is not None and structured_comment_entries:
            for ev in structured_comment_entries:
                c_id_str = str(ev.get("comment_id", "")).strip()
                q = str(ev.get("quote") or "").strip()
                if c_id_str and c_id_str not in comments_by_id:
                    errors.append(
                        f"[{cid}] source_evidence comment entry references unknown comment_id={c_id_str!r}."
                    )
                    native_comment_ok = False
                elif c_id_str:
                    c_rec = comments_by_id[c_id_str]
                    if q and not text_matches(q, c_rec.get("comment_text", "")):
                        errors.append(
                            f"[{cid}] Comment quote for comment_id={c_id_str!r} does not match verbatim word/comments.xml text {c_rec.get('comment_text')!r}."
                        )
                        native_comment_ok = False
                elif q and comment_corpus and not text_matches(q, comment_corpus):
                    errors.append(
                        f"[{cid}] Comment quote {q!r} not found verbatim in word/comments.xml."
                    )
                    native_comment_ok = False

        # Native comment completeness check (must quote verbatim in source_evidence or resolved evidence)
        if ledger_entry and ledger_entry.get("linked_comments"):
            combined_ev_text = "\n".join(
                [str(e.get("quote") or "") for e in structured_comment_entries] + flat_evidence_texts
            )
            for lc in ledger_entry["linked_comments"]:
                req_cid = str(lc.get("comment_id", "")).strip()
                req_text = (lc.get("comment_text") or "").strip()
                if not req_text:
                    continue
                found_in_struct = any(
                    text_matches(str(e.get("quote") or "").strip(), req_text)
                    or text_matches(req_text, str(e.get("quote") or "").strip())
                    for e in structured_comment_entries
                    if (not e.get("comment_id") or str(e.get("comment_id")).strip() == req_cid)
                )
                found_in_flat = text_matches(req_text, combined_ev_text)
                if not (found_in_struct or found_in_flat):
                    errors.append(
                        f"[{cid}] Candidate has anchored native comment (comment_id={req_cid!r}, text={req_text!r}) missing from source_evidence."
                    )
                    native_comment_ok = False

            if not has_comment_isolation_guardrail(hd):
                warnings.append(
                    f"[{cid}] Candidate has anchored native comment(s); recommend stating a non-body comment-isolation guardrail in handling_direction."
                )

        # Advisory warning (non-blocking) for competing occurrences
        if ledger_entry and ledger_entry.get("competing_occurrences"):
            comp_texts = [str(c.get("paragraph_text") or "") for c in ledger_entry["competing_occurrences"]]
            all_ev_quotes = structured_body_quotes + flat_evidence_texts
            if not any(
                any(text_matches(q, ct) for ct in comp_texts if ct)
                for q in all_ev_quotes
                if q and normalize_for_compare(q) != normalize_for_compare(str(ledger_entry.get("anchor") or ""))
            ):
                warnings.append(
                    f"[{cid}] Repeated anchor had competing occurrences; consider citing distinguishing context for auditability."
                )

        # Illegal full-sentence rewrite markers in handling_direction
        hd_lower = hd.lower()
        for marker in REWRITE_MARKERS:
            if marker.lower() in hd_lower:
                errors.append(
                    f"[{cid}] 'handling_direction' contains illegal full-sentence rewrite marker {marker!r}. "
                    f"Provide editing action + protection boundary instead of a rewritten sentence."
                )
                no_rewrite_ok = False
                break

    # 7. Language drift check
    lang_ok = True
    source_sample = body_corpus or stringify_field((input_data or {}).get("instruction"))
    src_lang = detect_dominant_language(source_sample)
    out_lang = detect_dominant_language("\n".join(output_text_samples))
    if src_lang in ("zh", "en") and out_lang in ("zh", "en") and src_lang != out_lang:
        errors.append(
            f"Language drift detected: source manuscript/input is predominantly '{src_lang}', but output rationales are '{out_lang}'."
        )
        lang_ok = False
    checks["language_consistency"] = lang_ok

    checks["item_fields"] = item_fields_ok
    checks["strict_binary_judgment"] = binary_judgment_ok
    checks["rationale_quality"] = rationale_quality_ok
    checks["grounded_source_evidence"] = evidence_grounded_ok
    checks["native_comment_grounding"] = native_comment_ok
    checks["no_full_sentence_rewrite"] = no_rewrite_ok

    return {
        "passed": len(errors) == 0,
        "case_id": case_id,
        "result_count": len(result_list),
        "expected_count": len(expected_ids),
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify academic writing judgment output JSON (non-blocking by default; --strict exits non-zero on errors)."
    )
    parser.add_argument("--output", required=True, help="Path to judgment output JSON")
    parser.add_argument("--input", help="Optional path to case input.json")
    parser.add_argument(
        "--extracted",
        help="Optional path to JSON produced by extract_docx_judgment.py",
    )
    parser.add_argument("--report", help="Optional path to write verification report JSON")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 when any hard error is found (default: exit 0 with structured JSON).",
    )
    args = parser.parse_args(argv)

    output_data = json.loads(Path(args.output).read_text(encoding="utf-8"))
    input_data = json.loads(Path(args.input).read_text(encoding="utf-8")) if args.input else None
    extracted_data = (
        json.loads(Path(args.extracted).read_text(encoding="utf-8")) if args.extracted else None
    )

    report = verify_output(output_data, input_data=input_data, extracted_data=extracted_data)
    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        rp = Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(encoded + "\n", encoding="utf-8")
    else:
        print(encoded)
    if args.strict and not report["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
