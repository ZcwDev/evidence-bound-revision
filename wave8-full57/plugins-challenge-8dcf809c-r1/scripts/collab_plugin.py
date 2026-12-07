#!/usr/bin/env python3
"""Deterministic Research-Group Collaboration Plugin Engine (Python 3.9+ stdlib).

Provides offline-testable primitives for multi-member research collaboration:
  - init-handoff  : create a versioned handoff packet with contributor attribution
  - merge-reviews : merge independent collaborator reviews with 100% item conservation
  - adjudicate    : record consensus decisions & increment revision without erasing history
  - sync-plan     : generate an honest external-service sync plan with offline degradation
  - demo          : run a self-contained synthetic_demo end-to-end workflow
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = "1.0.0"

EXTERNAL_TARGETS: Dict[str, List[str]] = {
    "feishu": ["FEISHU_WEBHOOK_URL", "FEISHU_APP_TOKEN"],
    "slack": ["SLACK_BOT_TOKEN", "SLACK_CHANNEL_ID"],
    "github": ["GITHUB_TOKEN", "GITHUB_REPOSITORY"],
    "notion": ["NOTION_API_KEY", "NOTION_DATABASE_ID"],
    "shared_nas": ["LAB_SHARED_DIR"],
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Optional[Path], payload: Any) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if path is None:
        sys.stdout.write(text)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def extract_item_id(item: Dict[str, Any]) -> str:
    for key in ("id", "item_id", "paper_id", "panel_id", "task_id"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, int):
            return str(val)
    return ""


def resolve_optional_path(raw_path: str, base_dir: Optional[Path]) -> Optional[Path]:
    if not raw_path or not isinstance(raw_path, str):
        return None
    p = Path(raw_path)
    if p.is_absolute():
        return p if p.exists() and p.is_file() else None
    if base_dir is not None:
        cand = base_dir / p
        if cand.exists() and cand.is_file():
            return cand
    if p.exists() and p.is_file():
        return p
    return None


def compute_cohens_kappa(pairs: List[Tuple[str, str]]) -> Optional[float]:
    if not pairs:
        return None
    n = len(pairs)
    po = sum(1 for a, b in pairs if a == b) / n
    c1 = Counter(a for a, _ in pairs)
    c2 = Counter(b for _, b in pairs)
    labels = set(c1.keys()) | set(c2.keys())
    pe = sum((c1[lbl] / n) * (c2[lbl] / n) for lbl in labels)
    if abs(1.0 - pe) < 1e-12:
        return 1.0 if abs(1.0 - po) < 1e-12 else 0.0
    return round((po - pe) / (1.0 - pe), 4)


def cmd_init_handoff(args: argparse.Namespace) -> int:
    items_path = Path(args.items)
    raw = load_json(items_path)
    raw_items = raw.get("items") if isinstance(raw, dict) else raw
    if not isinstance(raw_items, list):
        raise ValueError("Input items JSON must be a list or an object with an 'items' list.")

    base_dir = Path(args.base_dir) if args.base_dir else items_path.parent
    seen_ids = set()
    normalized_items: List[Dict[str, Any]] = []
    for idx, entry in enumerate(raw_items):
        if not isinstance(entry, dict):
            raise ValueError(f"Item at index {idx} must be a JSON object.")
        item_id = extract_item_id(entry)
        if not item_id:
            raise ValueError(f"Item at index {idx} is missing a non-empty id/item_id/paper_id/panel_id.")
        if item_id in seen_ids:
            raise ValueError(f"Duplicate item id detected: {item_id}")
        seen_ids.add(item_id)

        norm = dict(entry)
        norm["id"] = item_id
        for path_field in ("source_path", "raw_image", "artifact_path"):
            ref = norm.get(path_field)
            if isinstance(ref, str) and ref.strip():
                resolved = resolve_optional_path(ref, base_dir)
                if resolved is not None and not norm.get("sha256"):
                    norm["sha256"] = sha256_file(resolved)
        normalized_items.append(norm)

    handoff_id = args.handoff_id or f"{args.workflow}-{hashlib.sha256(items_path.read_bytes()).hexdigest()[:8]}"
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    payload: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "handoff_id": handoff_id,
        "workflow": args.workflow,
        "revision": 1,
        "owner": args.owner,
        "contributors": [args.owner],
        "evidence_level": args.evidence_level,
        "created_at": now,
        "item_count": len(normalized_items),
        "items": normalized_items,
        "revision_history": [
            {
                "revision": 1,
                "action": "init-handoff",
                "actor": args.owner,
                "timestamp": now,
                "item_count": len(normalized_items),
            }
        ],
        "sources": [
            {
                "path": str(items_path),
                "sha256": sha256_file(items_path),
                "role": "handoff_input_items",
            }
        ],
        "uncertainties": [],
    }
    if args.evidence_level == "synthetic_demo":
        payload["uncertainties"].append(
            {
                "type": "synthetic_demo_only",
                "description": "Handoff packet is marked synthetic_demo and must not be counted as real collaborator usage.",
            }
        )

    out_path = Path(args.output) if args.output else None
    write_json(out_path, payload)
    return 0


def parse_review_file(path: Path) -> Tuple[str, List[Dict[str, Any]]]:
    data = load_json(path)
    if isinstance(data, dict):
        reviewer = str(data.get("reviewer") or data.get("contributor") or path.stem).strip()
        decisions = data.get("decisions") or data.get("reviews") or data.get("annotations") or []
        if not isinstance(decisions, list):
            raise ValueError(f"Review file {path} must contain a list under 'decisions'/'reviews'/'annotations'.")
        return reviewer, decisions
    if isinstance(data, list):
        reviewer = path.stem
        for row in data:
            if isinstance(row, dict) and (row.get("reviewer") or row.get("contributor")):
                reviewer = str(row.get("reviewer") or row.get("contributor")).strip()
                break
        return reviewer, data
    raise ValueError(f"Unsupported review JSON structure in {path}.")


def cmd_merge_reviews(args: argparse.Namespace) -> int:
    handoff_path = Path(args.handoff)
    handoff = load_json(handoff_path)
    items = handoff.get("items")
    if not isinstance(items, list):
        raise ValueError("Handoff JSON must contain an 'items' list.")

    item_map: Dict[str, Dict[str, Any]] = {}
    ordered_ids: List[str] = []
    for entry in items:
        item_id = extract_item_id(entry)
        if not item_id:
            raise ValueError("Handoff contains an item without an id.")
        item_map[item_id] = dict(entry)
        ordered_ids.append(item_id)

    reviews_by_item: Dict[str, List[Dict[str, Any]]] = {iid: [] for iid in ordered_ids}
    contributors: List[str] = list(handoff.get("contributors") or [])
    if handoff.get("owner") and handoff["owner"] not in contributors:
        contributors.insert(0, handoff["owner"])

    unmatched_review_items: List[Dict[str, Any]] = []
    duplicate_review_entries: List[Dict[str, Any]] = []
    sources: List[Dict[str, Any]] = list(handoff.get("sources") or [])
    sources.append({"path": str(handoff_path), "sha256": sha256_file(handoff_path), "role": "handoff_packet"})

    review_reviewers: List[str] = []
    for rev_arg in args.reviews:
        rev_path = Path(rev_arg)
        reviewer, decisions = parse_review_file(rev_path)
        if reviewer not in contributors:
            contributors.append(reviewer)
        if reviewer not in review_reviewers:
            review_reviewers.append(reviewer)
        sources.append({"path": str(rev_path), "sha256": sha256_file(rev_path), "role": f"review:{reviewer}"})

        seen_for_reviewer = set()
        for row in decisions:
            if not isinstance(row, dict):
                continue
            iid = extract_item_id(row)
            if iid not in reviews_by_item:
                unmatched_review_items.append({"reviewer": reviewer, "id": iid, "raw": row})
                continue
            if iid in seen_for_reviewer:
                duplicate_review_entries.append({"reviewer": reviewer, "id": iid})
                continue
            seen_for_reviewer.add(iid)
            reviews_by_item[iid].append(
                {
                    "reviewer": str(row.get("reviewer") or row.get("contributor") or reviewer).strip(),
                    "decision": str(row.get("decision") or row.get("verdict") or row.get("status") or "").strip(),
                    "rationale": str(row.get("rationale") or row.get("comment") or row.get("note") or "").strip(),
                    "annotations": row.get("annotations") if isinstance(row.get("annotations"), list) else [],
                    "needs_discussion": bool(row.get("needs_discussion", False)),
                }
            )

    merged_items: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []
    paired_decisions: List[Tuple[str, str]] = []
    unanimous_count = 0
    conflict_count = 0
    single_review_count = 0
    pending_count = 0

    for iid in ordered_ids:
        base = dict(item_map[iid])
        revs = reviews_by_item[iid]
        distinct_decisions = {r["decision"] for r in revs if r["decision"]}
        flagged_discussion = any(r.get("needs_discussion") for r in revs)

        if len(revs) == 0:
            status = "pending"
            pending_count += 1
        elif len(revs) == 1:
            status = "conflict" if flagged_discussion else "single_review"
            if status == "conflict":
                conflict_count += 1
            else:
                single_review_count += 1
        else:
            if len(revs) == 2 and revs[0]["decision"] and revs[1]["decision"]:
                paired_decisions.append((revs[0]["decision"], revs[1]["decision"]))
            if len(distinct_decisions) == 1 and not flagged_discussion:
                status = "unanimous"
                unanimous_count += 1
            else:
                status = "conflict"
                conflict_count += 1

        merged_entry = dict(base)
        merged_entry["reviews"] = revs
        merged_entry["review_status"] = status
        if status == "unanimous" and distinct_decisions:
            merged_entry["final_decision"] = next(iter(distinct_decisions))
        merged_items.append(merged_entry)

        if status == "conflict":
            conflicts.append(
                {
                    "id": iid,
                    "title": base.get("title") or base.get("panel") or base.get("name") or iid,
                    "abstract": base.get("abstract") or base.get("summary") or "",
                    "raw_image": base.get("raw_image"),
                    "crop_box": base.get("crop_box"),
                    "reviews": revs,
                    "resolution_status": "unresolved",
                }
            )

    reviewed_by_multiple = unanimous_count + sum(
        1 for item in merged_items if item["review_status"] == "conflict" and len(item["reviews"]) >= 2
    )
    agreement_rate = round(unanimous_count / reviewed_by_multiple, 4) if reviewed_by_multiple > 0 else None
    kappa = compute_cohens_kappa(paired_decisions) if len(review_reviewers) == 2 and paired_decisions else None

    next_rev = int(handoff.get("revision", 1)) + 1
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    history = list(handoff.get("revision_history") or [])
    history.append(
        {
            "revision": next_rev,
            "action": "merge-reviews",
            "actors": review_reviewers,
            "timestamp": now,
            "item_count": len(merged_items),
            "conflict_count": len(conflicts),
        }
    )

    output_ids = {item["id"] for item in merged_items}
    missing_ids = [iid for iid in ordered_ids if iid not in output_ids]
    payload: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "handoff_id": handoff.get("handoff_id", "unknown"),
        "workflow": handoff.get("workflow", "unknown"),
        "revision": next_rev,
        "owner": handoff.get("owner", ""),
        "contributors": contributors,
        "evidence_level": handoff.get("evidence_level", "unverified"),
        "merged_at": now,
        "item_count": len(merged_items),
        "items": merged_items,
        "conflicts": conflicts,
        "unmatched_review_items": unmatched_review_items,
        "duplicate_review_entries": duplicate_review_entries,
        "metrics": {
            "total_items": len(merged_items),
            "reviewed_by_multiple": reviewed_by_multiple,
            "unanimous_count": unanimous_count,
            "conflict_count": len(conflicts),
            "single_review_count": single_review_count,
            "pending_count": pending_count,
            "agreement_rate": agreement_rate,
            "cohens_kappa": kappa,
        },
        "conservation": {
            "input_item_count": len(ordered_ids),
            "output_item_count": len(merged_items),
            "preserved": len(missing_ids) == 0 and len(merged_items) == len(ordered_ids),
            "missing_ids": missing_ids,
        },
        "revision_history": history,
        "sources": sources,
        "uncertainties": list(handoff.get("uncertainties") or []),
    }
    if unmatched_review_items:
        payload["uncertainties"].append(
            {
                "type": "unmatched_review_items",
                "description": f"{len(unmatched_review_items)} review entries referenced item IDs absent from the handoff packet.",
            }
        )

    out_path = Path(args.output) if args.output else None
    write_json(out_path, payload)
    return 0


def cmd_adjudicate(args: argparse.Namespace) -> int:
    merged_path = Path(args.merged)
    decisions_path = Path(args.decisions)
    merged = load_json(merged_path)
    dec_raw = load_json(decisions_path)

    if isinstance(dec_raw, dict):
        adjudicator = str(dec_raw.get("adjudicator") or dec_raw.get("actor") or "consensus_panel").strip()
        resolutions = dec_raw.get("resolutions") or dec_raw.get("decisions") or []
    elif isinstance(dec_raw, list):
        adjudicator = "consensus_panel"
        resolutions = dec_raw
    else:
        raise ValueError("Decisions JSON must be an object with 'resolutions' or a list.")

    res_by_id: Dict[str, Dict[str, Any]] = {}
    for row in resolutions:
        if not isinstance(row, dict):
            continue
        iid = extract_item_id(row)
        if iid:
            res_by_id[iid] = row

    items = merged.get("items")
    if not isinstance(items, list):
        raise ValueError("Merged artifact must contain an 'items' list.")

    updated_items: List[Dict[str, Any]] = []
    resolved_conflicts: List[Dict[str, Any]] = []
    unresolved_conflicts: List[Dict[str, Any]] = []
    input_ids: List[str] = []

    for item in items:
        iid = extract_item_id(item)
        input_ids.append(iid)
        out_item = dict(item)
        res = res_by_id.get(iid)
        if res is not None:
            final_decision = str(res.get("final_decision") or res.get("decision") or "").strip()
            rationale = str(res.get("rationale") or res.get("resolution_rationale") or "").strip()
            if not final_decision or not rationale:
                raise ValueError(f"Adjudication for item '{iid}' requires non-empty final_decision and rationale.")
            out_item["final_decision"] = final_decision
            out_item["resolution_rationale"] = rationale
            out_item["adjudicated_by"] = str(res.get("adjudicator") or adjudicator).strip()
            if res.get("action_owner"):
                out_item["action_owner"] = str(res["action_owner"]).strip()
            out_item["review_status"] = "resolved"
            resolved_conflicts.append(
                {
                    "id": iid,
                    "final_decision": final_decision,
                    "resolution_rationale": rationale,
                    "adjudicated_by": out_item["adjudicated_by"],
                }
            )
        elif out_item.get("review_status") == "conflict":
            unresolved_conflicts.append(
                {
                    "id": iid,
                    "title": out_item.get("title") or iid,
                    "reviews": out_item.get("reviews") or [],
                }
            )
        updated_items.append(out_item)

    contributors = list(merged.get("contributors") or [])
    if adjudicator not in contributors:
        contributors.append(adjudicator)

    next_rev = int(merged.get("revision", 2)) + 1
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    history = list(merged.get("revision_history") or [])
    history.append(
        {
            "revision": next_rev,
            "action": "adjudicate",
            "actor": adjudicator,
            "timestamp": now,
            "resolved_count": len(resolved_conflicts),
            "unresolved_count": len(unresolved_conflicts),
        }
    )

    output_ids = {extract_item_id(x) for x in updated_items}
    missing_ids = [iid for iid in input_ids if iid not in output_ids]
    sources = list(merged.get("sources") or [])
    sources.append({"path": str(decisions_path), "sha256": sha256_file(decisions_path), "role": "adjudication_decisions"})

    payload: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "handoff_id": merged.get("handoff_id", "unknown"),
        "workflow": merged.get("workflow", "unknown"),
        "revision": next_rev,
        "owner": merged.get("owner", ""),
        "contributors": contributors,
        "evidence_level": merged.get("evidence_level", "unverified"),
        "adjudicated_at": now,
        "item_count": len(updated_items),
        "items": updated_items,
        "resolved_conflicts": resolved_conflicts,
        "unresolved_conflicts": unresolved_conflicts,
        "conservation": {
            "input_item_count": len(input_ids),
            "output_item_count": len(updated_items),
            "preserved": len(missing_ids) == 0 and len(updated_items) == len(input_ids),
            "missing_ids": missing_ids,
        },
        "revision_history": history,
        "sources": sources,
        "uncertainties": list(merged.get("uncertainties") or []),
    }
    if unresolved_conflicts:
        payload["uncertainties"].append(
            {
                "type": "unresolved_conflicts_remaining",
                "description": f"{len(unresolved_conflicts)} conflict items still require collaborator discussion.",
            }
        )

    out_path = Path(args.output) if args.output else None
    write_json(out_path, payload)
    return 0


def cmd_sync_plan(args: argparse.Namespace) -> int:
    artifact_path = Path(args.artifact)
    if not artifact_path.exists():
        raise FileNotFoundError(f"Artifact file not found: {artifact_path}")
    target = args.target
    req_vars = EXTERNAL_TARGETS[target]
    env_status = {var: bool(os.environ.get(var, "").strip()) for var in req_vars}
    all_present = all(env_status.values())

    uncertainties: List[Dict[str, str]] = []
    if not all_present:
        missing = [k for k, v in env_status.items() if not v]
        status = "blocked_missing_credential"
        uncertainties.append(
            {
                "type": "missing_external_credential",
                "description": f"Missing environment variable(s) for {target}: {', '.join(missing)}. Degraded to offline_file_handoff.",
            }
        )
    else:
        status = "dry_run_ready"
        uncertainties.append(
            {
                "type": "offline_dry_run_only",
                "description": f"Credentials detected in environment for {target}, but sync-plan never performs live network calls or fabricates remote API success.",
            }
        )

    payload = {
        "schema_version": SCHEMA_VERSION,
        "target": target,
        "artifact_path": str(artifact_path),
        "artifact_sha256": sha256_file(artifact_path),
        "status": status,
        "offline": True,
        "credential_present": all_present,
        "synced": False,
        "fallback_mode": "offline_file_handoff",
        "required_env_vars": env_status,
        "recommended_handoff_action": f"Share {artifact_path.name} and its SHA-256 digest via lab file handoff until {target} sync is executed in an authenticated DSH runtime.",
        "uncertainties": uncertainties,
    }
    out_path = Path(args.output) if args.output else None
    write_json(out_path, payload)
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    items = [
        {
            "id": "P001",
            "title": "Urban green space visitation during COVID-19 lockdowns",
            "abstract": "Longitudinal survey of 1200 residents measuring park visitation frequency before and during lockdowns.",
        },
        {
            "id": "P002",
            "title": "Indoor houseplant care and remote worker stress",
            "abstract": "Cross-sectional questionnaire on indoor potted plants without outdoor urban green space measurements.",
        },
        {
            "id": "P003",
            "title": "Mobility traces in peri-urban forest parks in 2020",
            "abstract": "Mobile GPS mobility dataset analyzing peri-urban forest park visits during pandemic restrictions.",
        },
    ]
    review_a = {
        "reviewer": "researcher_a",
        "decisions": [
            {"id": "P001", "decision": "include", "rationale": "Direct urban green space visitation data during lockdown."},
            {"id": "P002", "decision": "exclude", "rationale": "Indoor plants only; outside outdoor green space scope."},
            {"id": "P003", "decision": "include", "rationale": "Peri-urban forest parks are accessible urban green space."},
        ],
    }
    review_b = {
        "reviewer": "researcher_b",
        "decisions": [
            {"id": "P001", "decision": "include", "rationale": "Matches population, exposure, and outcome criteria."},
            {"id": "P002", "decision": "exclude", "rationale": "Not an outdoor urban green space study."},
            {"id": "P003", "decision": "exclude", "rationale": "Unclear whether peri-urban forest counts as urban park."},
        ],
    }
    decisions = {
        "adjudicator": "researcher_a+researcher_b",
        "resolutions": [
            {
                "id": "P003",
                "final_decision": "include",
                "rationale": "Protocol Section 2.1 includes peri-urban public parks within metropolitan transit bounds.",
                "action_owner": "researcher_b",
            }
        ],
    }

    items_path = out_dir / "items.json"
    rev_a_path = out_dir / "review_a.json"
    rev_b_path = out_dir / "review_b.json"
    dec_path = out_dir / "decisions.json"
    handoff_path = out_dir / "handoff.json"
    merged_path = out_dir / "merged.json"
    adjudicated_path = out_dir / "adjudicated.json"
    sync_plan_path = out_dir / "sync_plan.json"
    result_path = out_dir / "demo_result.json"

    write_json(items_path, items)
    write_json(rev_a_path, review_a)
    write_json(rev_b_path, review_b)
    write_json(dec_path, decisions)

    cmd_init_handoff(
        argparse.Namespace(
            workflow="dual_screening",
            owner="researcher_a",
            items=str(items_path),
            handoff_id="demo-dual-screening-001",
            evidence_level="synthetic_demo",
            base_dir=str(out_dir),
            output=str(handoff_path),
        )
    )
    cmd_merge_reviews(
        argparse.Namespace(
            handoff=str(handoff_path),
            reviews=[str(rev_a_path), str(rev_b_path)],
            output=str(merged_path),
        )
    )
    cmd_adjudicate(
        argparse.Namespace(
            merged=str(merged_path),
            decisions=str(dec_path),
            output=str(adjudicated_path),
        )
    )
    cmd_sync_plan(
        argparse.Namespace(
            artifact=str(adjudicated_path),
            target="feishu",
            output=str(sync_plan_path),
        )
    )

    merged_data = load_json(merged_path)
    adj_data = load_json(adjudicated_path)
    sync_data = load_json(sync_plan_path)
    demo_result = {
        "schema_version": SCHEMA_VERSION,
        "status": "partial",
        "evidence_level": "synthetic_demo",
        "claimed_real_collaborator": False,
        "rubric_assessment": {
            "real_usage_and_benefit": 0,
            "note": "Synthetic demo only; real collaborator usage requires non-synthetic collaborator artifacts.",
        },
        "summary": {
            "handoff_id": adj_data["handoff_id"],
            "revision": adj_data["revision"],
            "item_count": adj_data["item_count"],
            "initial_conflicts": len(merged_data["conflicts"]),
            "resolved_conflicts": len(adj_data["resolved_conflicts"]),
            "unresolved_conflicts": len(adj_data["unresolved_conflicts"]),
            "agreement_rate": merged_data["metrics"]["agreement_rate"],
            "cohens_kappa": merged_data["metrics"]["cohens_kappa"],
            "sync_status": sync_data["status"],
        },
        "sources": [
            {"path": str(handoff_path), "sha256": sha256_file(handoff_path)},
            {"path": str(merged_path), "sha256": sha256_file(merged_path)},
            {"path": str(adjudicated_path), "sha256": sha256_file(adjudicated_path)},
            {"path": str(sync_plan_path), "sha256": sha256_file(sync_plan_path)},
        ],
        "uncertainties": [
            {
                "type": "synthetic_demo_only",
                "description": "End-to-end demo uses synthetic screening records; replace with real collaborator reviews before final submission.",
            }
        ],
    }
    write_json(result_path, demo_result)
    sys.stdout.write(json.dumps({"ok": True, "out_dir": str(out_dir), "result": str(result_path)}, ensure_ascii=False) + "\n")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Research-Group Collaboration Plugin Engine")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-handoff", help="Initialize a versioned handoff packet")
    p_init.add_argument("--workflow", required=True)
    p_init.add_argument("--owner", required=True)
    p_init.add_argument("--items", required=True)
    p_init.add_argument("--handoff-id", default=None)
    p_init.add_argument("--evidence-level", choices=["real_collaborator", "synthetic_demo", "unverified"], default="unverified")
    p_init.add_argument("--base-dir", default=None)
    p_init.add_argument("--output", default=None)

    p_merge = sub.add_parser("merge-reviews", help="Merge two or more collaborator review files")
    p_merge.add_argument("--handoff", required=True)
    p_merge.add_argument("--reviews", nargs="+", required=True)
    p_merge.add_argument("--output", default=None)

    p_adj = sub.add_parser("adjudicate", help="Apply consensus decisions to conflicts")
    p_adj.add_argument("--merged", required=True)
    p_adj.add_argument("--decisions", required=True)
    p_adj.add_argument("--output", default=None)

    p_sync = sub.add_parser("sync-plan", help="Generate an offline-safe external sync plan")
    p_sync.add_argument("--artifact", required=True)
    p_sync.add_argument("--target", choices=sorted(EXTERNAL_TARGETS.keys()), required=True)
    p_sync.add_argument("--output", default=None)

    p_demo = sub.add_parser("demo", help="Run a synthetic end-to-end demo workflow")
    p_demo.add_argument("--out-dir", required=True)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "init-handoff":
        return cmd_init_handoff(args)
    if args.command == "merge-reviews":
        return cmd_merge_reviews(args)
    if args.command == "adjudicate":
        return cmd_adjudicate(args)
    if args.command == "sync-plan":
        return cmd_sync_plan(args)
    if args.command == "demo":
        return cmd_demo(args)
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
