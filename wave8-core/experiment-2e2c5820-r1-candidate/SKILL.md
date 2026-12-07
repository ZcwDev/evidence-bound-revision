---
name: experimental-feasibility-assessment
description: Conduct source-grounded, auditable, multi-dimensional experimental feasibility reviews across 7 constraint categories, 4-state resource verification, step-by-step time/cost/sample arithmetic, finite parameter domains, risk-mitigation trees, ethics/safety gates, and calibrated Go/Conditional-Go/No-Go verdicts across 3 versioned candidate plans.
---

# Experimental Feasibility Assessment

Read `/input/case.json`, `task.md`, and every actual source file (PDF, CSV, JSON, DOCX, SOPs, equipment inventories, procurement/booking contracts) before judging—never infer specs from filenames or labels, and never treat omitted protocol details as satisfied (`omitted != satisfied`). Preserve exact `case_id` and every native `output_contract` field in `/app/output/result.json` (stage intermediates in `/app/work`). Treat organizer resource/price/booking contracts as prospective planning scenarios (`prospective_only: true`, `is_measured_future_response: false`)—never claim executed lab runs, confirmed vendor quotes, issued safety/IRB approvals, or measured future responses.

## 1. Seven-Category Checkable Review Matrix
Evaluate every candidate plan across all **7 mandatory constraint categories**, anchoring each judgment to exact source locations (`file`, `section`/`row`, `version`, `basis` in `SOP | equipment_manual | ethics_regulation | literature | organizer_contract | inventory`):
1. **Hypotheses, Variables & First-Principles Validity**: Verify physical, chemical, and biological plausibility (thermodynamics, kinetics, detection limit/LOD, SNR, dynamic range), operational variable definitions, biological vs. technical replication (`n_bio` vs. `n_tech`, never conflate `n_tech` with `n_bio`), and statistical power / minimum sample size.
2. **Controls**: Audit positive, negative, blank, vehicle/solvent, and sham controls matched to confounders and assay failure modes, with quantitative pass/fail criteria.
3. **Equipment & Materials (4-State Verification)**: Cross-check every instrument model, accuracy/spec, accessory, and reagent/consumable grade against the provided inventory and classify strictly into **`available` (`已具备`)**, **`outsourceable` (`可外协`)**, **`procurement_needed` (`需采购`)**, or **`unavailable` (`不具备`)**; tag non-substitutable items and approved substitutes explicitly.
4. **Time, Cost & Sample Arithmetic**: Reconcile step-by-step resource math against hard caps (`budget_cap`, `deadline_hours`/`deadline_days`, `sample_available`, `throughput_cap`) and verify sample source, total volume/count (including dead volume/contingency), storage stability, and alignment with ethics/procurement lead times.
5. **Finite Parameter Domains & Sensitivity**: Intersect equipment, material, SOP, and safety bounds into `[eff_min, eff_max]`. If `eff_min > eff_max`, declare `infeasible_domain` (hard blocker). Run sensitivity checks on critical assumptions (yield, failure rate, booking queue, reagent lead time, effect size) to identify break-even thresholds.
6. **Risks, Exceptions & Fallback Decision Tree**: Score concrete failure modes (equipment breakdown, batch variation, sample shortfall, parameter out-of-range, contamination, queue slip) by `probability × impact` with quantitative triggers, degradation paths, fallback plans, and human-escalation/stop-loss nodes.
7. **Ethics, Biosafety & Regulatory Compliance**: Check triggers for animal (`IACUC`), human/personal data (`IRB`/privacy), hazardous chemicals/radiologicals, biosafety (`BSL-1/2/3`), and dual-use/export controls; specify exact approval tier, required dossier, estimated review lead time, and `blocking: true` pre-start gate.

## 2. Exact Resource, Schedule & Cost Arithmetic
Compute transparent, auditable arithmetic directly from the protocol and organizer prospective contract:
- `total_runs = design_points * replicates_per_point + control_runs + confirmation_runs + contingency_runs`
- `batches = ceil(total_runs / parallel_slots)`, `machine_hours = setup_hours + total_runs * hours_per_run`
- `wall_hours = setup_hours + batches * hours_per_run + wait_hours + turnaround_hours` (track `operator_hours` and critical-path procurement/approval lead times separately)
- `total_cost = fixed_booking_fee + machine_hours * machine_cost_per_hour + total_runs * consumable_cost_per_run + procurement_cost + outsourcing_cost`
- Verify physical/reagent math where applicable: dilution conservation (`C1 * V1 = C2 * V2`), mass/molarity (`g/L = M * MW`), RCF (`1.118e-5 * r_cm * RPM^2`), and signal-to-noise vs. instrument LOD.
- Flag every cap overrun (`total_cost > budget_cap`, `wall_hours > deadline_hours`, `total_days > deadline_days`, `required_samples > sample_available`) as a hard blocker unless an explicit, arithmetically verified fallback resolves it.
- Report break-even sensitivity thresholds on key bottlenecks (e.g., max tolerable failure rate, max reagent lead time, min detectable effect size) so reviewers can independently reproduce the verdict.

## 3. Versioned Comparison, Edge Cases & Calibrated Verdicts
- For **3 versioned candidate plans** (`v1`, `v2`, `v3`), compare parameter deltas, constraint satisfaction, cost/time/power trade-offs, and unresolved blockers side-by-side with explicit `change_records`.
- Handle messy inputs explicitly: flag missing pages, absent parameters, unspecified equipment specs, unresolved ethics status, and internal protocol self-contradictions (e.g., step text vs. BOM/schedule table) without silently reconciling them.
- Calibrate each plan's verdict strictly against blockers and evidence:
  - **`go` (`可行`)**: ZERO unresolved hard blockers, all hard budget/deadline/sample/power/domain/safety/ethics gates pass, and no critical missing inputs.
  - **`conditional_go` (`有条件可行`)**: No physical impossibility or unfixable cap breach, only remediable barriers (procurement/outsourcing within deadline, pending IRB/IACUC/BSL clearance, confirmable specs). MUST enumerate concrete, actionable **conditions** (owner/tier, required artifact, lead time, acceptance test)—never stop at vague `"建议进一步确认"`.
  - **`no_go` (`不可行`)**: Any unresolved hard blocker (physical/LOD impossibility, `eff_min > eff_max`, hard budget/deadline/sample overrun with no viable fallback, unavailable non-substitutable equipment, prohibited biosafety/ethics barrier, or severe underpowering).
  - **`insufficient_information` (`信息不足`)**: Lab inventory, pricing, sample stock, or regulatory clearance is unprovided; declare exact missing inputs in `uncertainties` and `confirmation_items` instead of inventing vendor quotes or lead times.
- Set honest `status` (`complete`, `needs_verification`, `partial`, `partial_with_conflicts`, `insufficient_evidence`), separating missing materials, unresolvable judgments, and execution failures explicitly.

## 4. Deterministic Feasibility Audit CLI (Python 3.9+ Stdlib)
Run `/skills/weekly-skill/scripts/feasibility_audit.py` (non-blocking by default—exits `0` with structured `errors`/`warnings` JSON; pass `--strict` to exit `1` on hard arithmetic, blocker-verdict, domain, or anti-fabrication errors):

```bash
python3 /skills/weekly-skill/scripts/feasibility_audit.py inventory /input -o /app/work/inventory.json
python3 /skills/weekly-skill/scripts/feasibility_audit.py calc-check /app/output/result.json -o /app/work/calc-audit.json
python3 /skills/weekly-skill/scripts/feasibility_audit.py verify /app/output/result.json --contract /input/case.json -o /app/work/verify-audit.json
```

See `references/feasibility_checklist.md` for the complete 7-category rubric, 4-state resource criteria, and verdict decision tree, and `example/` for a minimal synthetic 3-version review schema (illustrative only; never submit as formal output).
