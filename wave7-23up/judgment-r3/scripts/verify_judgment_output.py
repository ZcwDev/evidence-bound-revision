#!/usr/bin/env python3
"""Deterministic output verifier for Academic Writing Judgment (ai-53cb5f80, r3).

Pure Python 3 standard library implementation.
Enforces all r2 + r3 checks:
1. Unified outer schema: case_id, result, evidence, status, uncertainties.
2. Per-item required fields: candidate_id, observed_feature, judgment,
   context_function, source_evidence, handling_direction.
3. Candidate ID reconciliation against input.json / candidate_groups / extracted JSON:
   zero missing, zero duplicate, zero fabricated IDs, exact 1 output per grouped candidate.
4. Strict binary judgment: only "应修改" or "应保留" allowed.
5. Anti-copy-paste: observed_feature != context_function.
6. Structured source_evidence objects: MUST be a non-empty list of
   {location, quote, is_comment?, comment_id?, author?} objects (flat strings REJECTED).
7. Verbatim grounding: body/table/footnote/endnote quotes verified against body corpus
   (strictly excluding comment_text); comment quotes verified against word/comments.xml.
8. Native comment completeness & isolation: whenever a candidate has anchored/linked
   native comment(s), EVERY linked comment must appear in source_evidence with
   is_comment=true, matching comment_id, verbatim comment_text quote, author (if present),
   AND handling_direction must state a non-body comment-isolation guardrail.
9. Repeated-anchor disambiguation: whenever a candidate has competing_occurrences,
   source_evidence must quote verbatim from a competing occurrence's context (not just
   the shared anchor string) so disambiguation is auditable.
10. No full-sentence rewrite in handling_direction.
11. Honest completion status ("partial" / "unable_to_judge") when materials or anchors
    are missing/unreadable/unresolved.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

REQUIRED_OUTER_FIELDS = ("case_id", "result", "evidence", "status", "uncertainties")
REQUIRED_ITEM_FIELDS = (
    "candidate_id",
    "observed_feature",
    "judgment",
    "context_function",
    "source_evidence",
    "handling_direction",
)

ALLOWED_JUDGMENTS = {"应修改", "应保留"}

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
    # Include anchored_text from comments (which is author body text), NEVER comment_text
    for c in extracted.get("comments", []):
        if c.get("anchored_text"):
            parts.append(c["anchored_text"])
    return "\n".join(parts)


def location_mentions_paragraph(location: str, para_idx: int | None) -> bool:
    if para_idx is None:
        return False
    patterns = (
        rf"\bP0*{para_idx}\b",
        rf"第\s*{para_idx}\s*段",
        rf"paragraph[_\s]*(?:index)?\s*[=:#]?\s*{para_idx}\b",
    )
    for pat in patterns:
        if re.search(pat, location, re.IGNORECASE):
            return True
    return False


def has_comment_isolation_guardrail(handling_direction: str) -> bool:
    low = handling_direction.lower()
    has_ref = any(m in low for m in COMMENT_REF_MARKERS)
    has_iso = any(m in low for m in COMMENT_ISOLATION_MARKERS)
    return has_ref and has_iso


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

    # 1. Outer schema check
    missing_outer = [k for k in REQUIRED_OUTER_FIELDS if k not in output_data]
    if missing_outer:
        errors.append(f"Missing required outer fields: {missing_outer}")
    checks["outer_schema"] = len(missing_outer) == 0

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

    # 2. Expected candidate IDs, ledger lookup, and readability state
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
        for item in input_data.get("candidates") or []:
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

    # 3. Honest status check when inputs/candidates are unreadable or missing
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

    # 4. Candidate ID reconciliation
    seen_ids: list[str] = []
    duplicate_ids: list[str] = []
    for idx, item in enumerate(result_list):
        if not isinstance(item, dict):
            errors.append(f"result[{idx}] must be an object.")
            continue
        cid = item.get("candidate_id")
        if not isinstance(cid, str) or not cid.strip():
            errors.append(f"result[{idx}] is missing non-empty 'candidate_id'.")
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

    # Build body corpus (strictly excluding comment_text)
    body_corpus = ""
    if extracted_data and extracted_data.get("document_blocks"):
        body_corpus = build_searchable_body_corpus(extracted_data)

    # 5. Per-item checks
    item_fields_ok = True
    binary_judgment_ok = True
    no_copypaste_ok = True
    structured_evidence_ok = True
    evidence_grounded_ok = True
    native_comment_ok = True
    competing_disamb_ok = True
    no_rewrite_ok = True

    for idx, item in enumerate(result_list):
        if not isinstance(item, dict):
            item_fields_ok = False
            continue
        cid = str(item.get("candidate_id", f"index:{idx}"))
        ledger_entry = ledger_by_cid.get(cid)

        # Required item fields
        missing_f = [
            f for f in REQUIRED_ITEM_FIELDS if f not in item or not stringify_field(item.get(f))
        ]
        if missing_f:
            errors.append(f"[{cid}] Missing or empty required item field(s): {missing_f}")
            item_fields_ok = False

        # Strict binary judgment
        j = item.get("judgment")
        if not isinstance(j, str) or j.strip() not in ALLOWED_JUDGMENTS:
            errors.append(
                f"[{cid}] Non-binary or invalid judgment {j!r}; must be strictly '应修改' or '应保留'."
            )
            binary_judgment_ok = False

        # Anti-copy-paste: observed_feature != context_function
        obs = stringify_field(item.get("observed_feature"))
        ctx = stringify_field(item.get("context_function"))
        if obs and ctx and normalize_for_compare(obs) == normalize_for_compare(ctx):
            errors.append(
                f"[{cid}] 'observed_feature' and 'context_function' are identical (copy-pasted)."
            )
            no_copypaste_ok = False

        # Structured source_evidence check (REJECT flat strings!)
        se_raw = item.get("source_evidence")
        ev_items: list[dict[str, Any]] = []
        if not isinstance(se_raw, list) or len(se_raw) == 0:
            errors.append(
                f"[{cid}] 'source_evidence' MUST be a non-empty JSON array of structured "
                f"{{location, quote, is_comment?, comment_id?}} objects (flat strings are rejected)."
            )
            structured_evidence_ok = False
        else:
            for e_idx, ev in enumerate(se_raw):
                if not isinstance(ev, dict):
                    errors.append(
                        f"[{cid}] source_evidence[{e_idx}] must be a structured object "
                        f"{{location, quote}}, got {type(ev).__name__} (flat strings are rejected)."
                    )
                    structured_evidence_ok = False
                    continue
                loc_val = ev.get("location")
                quote_val = ev.get("quote")
                is_comment_val = ev.get("is_comment", False)
                if not isinstance(loc_val, str) or not loc_val.strip():
                    errors.append(
                        f"[{cid}] source_evidence[{e_idx}] missing non-empty string 'location'."
                    )
                    structured_evidence_ok = False
                if not isinstance(quote_val, str) or len(quote_val.strip()) < 2:
                    errors.append(
                        f"[{cid}] source_evidence[{e_idx}] missing non-empty verbatim string 'quote' (len >= 2)."
                    )
                    structured_evidence_ok = False
                if not isinstance(is_comment_val, bool):
                    errors.append(
                        f"[{cid}] source_evidence[{e_idx}] 'is_comment' must be boolean if provided."
                    )
                    structured_evidence_ok = False
                if is_comment_val is True:
                    c_id_val = ev.get("comment_id")
                    if c_id_val is None or not str(c_id_val).strip():
                        errors.append(
                            f"[{cid}] source_evidence[{e_idx}] has is_comment=true but is missing 'comment_id'."
                        )
                        structured_evidence_ok = False
                ev_items.append(ev)

        # Verbatim grounding against extracted DOCX (body vs comments strictly separated)
        body_ev_items = [e for e in ev_items if not e.get("is_comment")]
        comment_ev_items = [e for e in ev_items if e.get("is_comment") is True]

        if ev_items and not body_ev_items:
            errors.append(
                f"[{cid}] 'source_evidence' must include at least one non-comment body/table/note evidence object."
            )
            evidence_grounded_ok = False

        if body_corpus and body_ev_items:
            for e_idx, ev in enumerate(body_ev_items):
                q = str(ev.get("quote") or "").strip()
                if q and not text_matches(q, body_corpus):
                    errors.append(
                        f"[{cid}] Ungrounded/hallucinated body quote in source_evidence[{e_idx}]: "
                        f"{q!r} not found verbatim in extracted DOCX body/tables/footnotes/endnotes."
                    )
                    evidence_grounded_ok = False

        if extracted_data is not None and comment_ev_items:
            for e_idx, ev in enumerate(comment_ev_items):
                c_id_str = str(ev.get("comment_id", "")).strip()
                q = str(ev.get("quote") or "").strip()
                if c_id_str not in comments_by_id:
                    errors.append(
                        f"[{cid}] source_evidence comment entry references unknown comment_id={c_id_str!r}."
                    )
                    native_comment_ok = False
                else:
                    c_rec = comments_by_id[c_id_str]
                    if q and not text_matches(q, c_rec.get("comment_text", "")):
                        errors.append(
                            f"[{cid}] Comment quote for comment_id={c_id_str!r} does not match "
                            f"verbatim word/comments.xml text {c_rec.get('comment_text')!r}."
                        )
                        native_comment_ok = False

        # Enforce native comment completeness + author + non-body isolation when candidate has linked comments
        hd = stringify_field(item.get("handling_direction"))
        if ledger_entry and ledger_entry.get("linked_comments"):
            for lc in ledger_entry["linked_comments"]:
                req_cid = str(lc.get("comment_id", "")).strip()
                req_text = (lc.get("comment_text") or "").strip()
                req_author = (lc.get("author") or "").strip()
                matching_ev = [
                    ev
                    for ev in comment_ev_items
                    if str(ev.get("comment_id", "")).strip() == req_cid
                ]
                if not matching_ev:
                    errors.append(
                        f"[{cid}] Candidate has anchored native comment (comment_id={req_cid!r}, "
                        f"author={req_author!r}), which MUST be quoted verbatim in source_evidence "
                        f"with is_comment=true and comment_id={req_cid!r}."
                    )
                    native_comment_ok = False
                else:
                    matched_text = any(
                        text_matches(str(ev.get("quote") or "").strip(), req_text)
                        for ev in matching_ev
                    )
                    if req_text and not matched_text:
                        errors.append(
                            f"[{cid}] Native comment comment_id={req_cid!r} quote does not match "
                            f"verbatim comment text {req_text!r}."
                        )
                        native_comment_ok = False
                    if req_author:
                        has_author = any(
                            req_author in str(ev.get("author") or "")
                            or req_author in str(ev.get("location") or "")
                            for ev in matching_ev
                        )
                        if not has_author:
                            errors.append(
                                f"[{cid}] Native comment comment_id={req_cid!r} is missing author "
                                f"{req_author!r} in source_evidence (author field or location)."
                            )
                            native_comment_ok = False

            if not has_comment_isolation_guardrail(hd):
                errors.append(
                    f"[{cid}] Candidate has anchored native comment(s), so 'handling_direction' MUST "
                    f"explicitly include a non-body comment-isolation guardrail (e.g., 批注非正文/与正文隔离/仅作只读约束)."
                )
                native_comment_ok = False

        # Enforce verbatim quoting of competing occurrence(s) when disambiguating repeated anchors
        if ledger_entry and ledger_entry.get("competing_occurrences"):
            anchor_norm = normalize_for_compare(
                str(ledger_entry.get("anchor") or ledger_entry.get("anchored_text") or "")
            )
            chosen_para_text = str(ledger_entry.get("paragraph_text") or "")
            competing_list = ledger_entry["competing_occurrences"]
            disamb_quoted = False

            for comp in competing_list:
                comp_text = str(comp.get("paragraph_text") or "")
                comp_pidx = (comp.get("location") or {}).get("paragraph_index")
                for ev in body_ev_items:
                    q = str(ev.get("quote") or "").strip()
                    loc_str = str(ev.get("location") or "")
                    if not q or not text_matches(q, comp_text):
                        continue
                    q_norm = normalize_for_compare(q)
                    # Must quote beyond just the repeated anchor phrase itself
                    if q_norm == anchor_norm:
                        continue
                    if comp_text != chosen_para_text:
                        if (not text_matches(q, chosen_para_text)) or location_mentions_paragraph(
                            loc_str, comp_pidx
                        ):
                            disamb_quoted = True
                            break
                    else:
                        disamb_quoted = True
                        break
                if disamb_quoted:
                    break

            if not disamb_quoted:
                comp_locs = [
                    f"P{c['location'].get('paragraph_index')}"
                    if (c.get("location") or {}).get("paragraph_index") is not None
                    else str(c.get("location"))
                    for c in competing_list
                ]
                errors.append(
                    f"[{cid}] Repeated anchor was disambiguated against competing occurrence(s) "
                    f"{comp_locs}, so 'source_evidence' MUST include a verbatim quote from the "
                    f"competing occurrence's surrounding context (not just the shared anchor string)."
                )
                competing_disamb_ok = False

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

    # Advisory warning if outer evidence omits common_instructions_log / candidate_ledger_check
    ev_outer = output_data.get("evidence")
    if isinstance(ev_outer, dict):
        if extracted_data and extracted_data.get("common_instructions_log") and "common_instructions_log" not in ev_outer:
            warnings.append(
                "Outer 'evidence' omits 'common_instructions_log' (recommended for auditability)."
            )
        if extracted_data and extracted_data.get("candidate_ledger_check") and "candidate_ledger_check" not in ev_outer:
            warnings.append(
                "Outer 'evidence' omits 'candidate_ledger_check' (recommended to prove non-flagged paragraphs were not spuriously added)."
            )

    checks["item_fields"] = item_fields_ok
    checks["strict_binary_judgment"] = binary_judgment_ok
    checks["observed_ne_context"] = no_copypaste_ok
    checks["structured_source_evidence"] = structured_evidence_ok
    checks["grounded_source_evidence"] = evidence_grounded_ok
    checks["native_comment_grounding_and_isolation"] = native_comment_ok
    checks["competing_occurrence_disambiguation"] = competing_disamb_ok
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
        description="Verify academic writing judgment output JSON against r3 schema and DOCX extraction."
    )
    parser.add_argument("--output", required=True, help="Path to judgment output JSON")
    parser.add_argument("--input", help="Optional path to case input.json")
    parser.add_argument(
        "--extracted",
        help="Optional path to JSON produced by extract_docx_judgment.py",
    )
    parser.add_argument("--report", help="Optional path to write verification report JSON")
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
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
