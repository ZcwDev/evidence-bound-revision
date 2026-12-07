# Experimental Feasibility Assessment Checklist & Decision Reference

This reference operationalizes the 7 mandatory constraint categories, 4-state resource verification, step-by-step arithmetic reconciliation, risk-mitigation trees, ethics/safety compliance paths, and calibrated Go/Conditional-Go/No-Go/Insufficient-Info verdicts.

---

## 1. Seven-Category Checkable Review Matrix

Every checklist item must record: `id`, `category`, `requirement`, `source_location` (`file`, `section`/`row`, `version`), `basis` (`SOP | equipment_manual | ethics_regulation | literature | organizer_contract | inventory`), `status` (`pass | conditional | fail | missing_in_protocol | unverified`), and `evidence`.

> **Anti-Silent-Assumption Rule**: Never mark an omitted or unspecified protocol item as `pass`. Use `missing_in_protocol` or `unverified`, record it in `uncertainties`, and escalate to `confirmation_items` if it gates execution.

| # | Category | Key Verification Checks | Typical Hard Blockers |
|---|---|---|---|
| 1 | **Hypotheses & Variables** (`hypotheses_variables`) | Operational definitions, physical/chemical/biological first-principles validity (thermodynamics, kinetics, LOD/LOQ, SNR, dynamic range), `n_bio` vs. `n_tech` separation, statistical power (`>= min_power`). | Physical/LOD impossibility; `n_bio < min_n_bio`; `statistical_power < min_power`. |
| 2 | **Controls** (`controls`) | Positive, negative, blank, vehicle/solvent, and sham controls matched to confounders and failure modes, with quantitative pass/fail criteria. | Uncontrolled dominant confounder invalidating primary readout. |
| 3 | **Equipment & Materials** (`equipment_materials`) | Instrument model, accuracy/resolution, required accessories, and reagent/consumable purity/grade matched against actual inventory. | `unavailable` (`不具备`) non-substitutable equipment or banned/restricted reagent. |
| 4 | **Time, Cost & Samples** (`time_cost_samples`) | Step-by-step run count, batches, `machine_hours`, `operator_hours`, `wall_hours`, procurement/approval lead time, cost breakdown, sample source/volume/stability. | `total_cost > budget_cap`; `wall_hours > deadline_hours`; `total_days > deadline_days`; `required_samples > sample_available`. |
| 5 | **Parameter Domains** (`parameter_domains`) | Intersection `[eff_min, eff_max]` across equipment limits, material stability, SOP tolerances, and safety limits; sensitivity break-even thresholds. | Empty intersection (`eff_min > eff_max` -> `infeasible_domain`). |
| 6 | **Risks & Exceptions** (`risks_exceptions`) | Probability (1–5) × Impact (1–5) matrix for equipment breakdown, batch variation, sample shortfall, out-of-range parameters, contamination, and queue slip; degradation path, fallback plan, stop-loss/human-escalation trigger. | High/critical risk (`score >= 12`) with zero viable mitigation or fallback. |
| 7 | **Ethics & Safety** (`ethics_safety`) | Triggers for animal (`IACUC`), human subjects/personal data (`IRB`/privacy), hazardous chemicals/radiologicals, biosafety (`BSL-1/2/3`), dual-use/export controls; exact approval tier, required dossier, lead time, PPE/engineering controls/waste disposal. | Unmet mandatory pre-start approval (`blocking: true` and `pending`/`not_submitted`/`rejected`) or prohibited biosafety level. |

---

## 2. Four-State Resource Classification

| Status (EN) | Status (ZH) | Criteria | Impact on Verdict |
|---|---|---|---|
| `available` | `已具备` | Present in provided lab inventory, calibrated/within spec, accessories & consumables on hand. | Supports `go`. |
| `outsourceable` | `可外协` | Not in-house, but available via documented core facility / CRO within budget and deadline caps. | Caps verdict at `conditional_go` until slot/contract confirmed. |
| `procurement_needed` | `需采购` | Purchasable reagent/consumable/accessory whose lead time + execution fits within deadline and budget. | Caps verdict at `conditional_go` until PO/delivery confirmed (or `no_go` if lead time breaches deadline). |
| `unavailable` | `不具备` | Absent from inventory, not outsourceable, and cannot be procured within caps. | Hard blocker (`no_go`) if non-substitutable; otherwise requires verified substitute. |

---

## 3. Exact Arithmetic & Sensitivity Protocol

1. **Runs**: `total_runs = design_points * replicates_per_point + control_runs + confirmation_runs + contingency_runs`
2. **Batches & Machine Hours**: `batches = ceil(total_runs / parallel_slots)`; `machine_hours = setup_hours + total_runs * hours_per_run`
3. **Wall-Clock & Calendar Time**: `wall_hours = setup_hours + batches * hours_per_run + wait_hours + turnaround_hours`; critical path = `max(procurement_lead_days, ethics_lead_days, booking_queue_days) + execution_days`
4. **Cost**: `total_cost = fixed_booking_fee + machine_hours * machine_cost_per_hour + total_runs * consumable_cost_per_run + procurement_cost + outsourcing_cost`
5. **Reagent / Physical Sanity**: `C1 * V1 = C2 * V2`, `g/L = M * MW`, `RCF = 1.118e-5 * r_cm * RPM^2`, and `expected_signal / noise >= target_SNR` above instrument LOD.
6. **Sensitivity Break-Even**: Report the threshold value at which a `go` / `conditional_go` plan flips to `no_go` (e.g., max tolerable failure rate, max reagent lead-time slip, minimum detectable effect size).

---

## 4. Calibrated Verdict Decision Tree

- **`go` (`可行`)**: ZERO unresolved hard blockers, all caps satisfied with verified arithmetic, all 7 categories checked, no critical missing information.
- **`conditional_go` (`有条件可行`)**: ZERO unfixable physical/cap blockers, only remediable barriers. MUST list concrete conditions: `[owner/approval tier, required artifact/action, lead time, quantitative pass criterion]`.
- **`no_go` (`不可行`)**: One or more unresolved hard blockers (`budget_overrun`, `deadline_overrun`, `sample_shortfall`, `infeasible_domain`, `physical_impossibility`, `underpowered`, `unavailable` non-substitutable resource, or prohibited ethics/biosafety barrier).
- **`insufficient_information` (`信息不足`)**: Key constraints (inventory, pricing, sample stock, or regulatory clearance) are unprovided; never fabricate vendor quotes, lead times, or lab clearances.
