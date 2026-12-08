# Experimental Protocol 6-Element Peer-Review Checklist

Use this reusable checklist to audit every generated or revised experimental protocol before final delivery.

## 1. Hypotheses, Variables & Replication
- [ ] Research objective decomposed into testable hypotheses (`H0`/`H1` or quantitative target).
- [ ] Independent, dependent, controlled, and confounding variables have operational definitions, measurement methods, units, and finite domains.
- [ ] Biological replicates (`n_bio`) are explicitly separated from technical replicates (`n_tech`); no statistical claim is made from `n_bio = 1`.
- [ ] Sample-size/power rationale, randomization, and blinding (or why blinding is infeasible) are stated.

## 2. Confounder-Matched Controls
- [ ] Positive, negative, blank, vehicle/solvent, sham, or dose-gradient controls are matched to the assay and experimental arms.
- [ ] Every control states the exact confounder or failure mode it rules out and its quantitative pass/fail threshold.
- [ ] Uniform control replication floor (`n_tech >= 3`) enforced on ALL controls (blank, negative, positive, autohydrolysis, spike-recovery) across every protocol version (`v1`, `v2`, `v3`).

## 3. Executable Steps, Equipment, Materials & Stoichiometry
- [ ] Every step binds concrete equipment models/ranges, consumable specs, reagents (concentration, mass/volume, purity), temperature, duration, and atmosphere/pH.
- [ ] Substitutable vs non-substitutable items are explicitly tagged with approved equivalents where substitutable.
- [ ] Zero vague non-executable phrasing (`"incubate briefly"`, `"add appropriate amount"`, `"适量"`, `"注意安全"`).
- [ ] Dilution math verified: `C1 * V1 = C2 * V2` and `V_stock + V_diluent = V_final` (with `g/L = M * MW` where converting mass/molar).
- [ ] Downstream stock-volume sufficiency verified: `available_volume_uL >= 1.10 * total_demand_uL` across `v1`/`v2`/`v3` (with `>= 10%` pipetting dead-volume overage), or explicit `fresh_per_plate: true` with exact per-batch mass/volume.
- [ ] Biochemical/matrix compatibility checked for buffer–enzyme–substrate side-reactions (e.g., nucleophilic buffer transphosphorylation, chelator–metal cofactor interference) with documented mitigations.
- [ ] Centrifugation specifies `RCF (× g)` or pairs `RPM` with `rotor_radius_cm`: `RCF = 1.118e-5 * r_cm * RPM^2`.

## 4. Prospective Time, Schedule & Budget Arithmetic
- [ ] `total_runs = design_points * replicates_per_point + control_runs + confirmation_runs + contingency_runs`
- [ ] `batches = ceil(total_runs / parallel_slots)`
- [ ] `machine_hours = setup_hours + total_runs * hours_per_run`
- [ ] `wall_hours = setup_hours + batches * hours_per_run`
- [ ] `total_cost = fixed_booking_fee + machine_hours * machine_cost_per_hour + total_runs * consumable_cost_per_run`
- [ ] Hard budget and time caps respected (or conflict explicitly declared). Marked `prospective_only: true`.

## 5. Finite Parameter Domains & 3 Versioned Candidate Plans
- [ ] Effective parameter domains `[eff_min, eff_max]` intersect equipment, material, and safety bounds with explicit provenance (`equipment_manual`, `pilot_experiment`, `literature`, `organizer_contract`) and out-of-range recovery actions.
- [ ] 3 distinct versioned candidate plans (`v1`, `v2`, `v3`) with unique `plan_id`/`version` and explicit `change_records` documenting bottleneck/failure-mode rationale and before/after parameter deltas.
- [ ] Symmetric 1-batch-per-plate layout preferred when within budget (or explicit inter-plate drift-bridge justification if batches span plates); shared reagent/EHS specs referenced once at top level rather than duplicated across plans.

## 6. QC Gates, Risks, Safety & Confirmation Boundaries
- [ ] Quantitative QC checkpoints (go/no-go criteria), stop-loss triggers, and fallback paths cover contamination, no signal, poor reproducibility, sample shortage, reagent stockout, and booking conflicts.
- [ ] Any high-hazard reagent/agent (corrosive acids/bases, acute-toxicity or reactive reagents, air/moisture-sensitive materials, strong oxidizers, mutagens/carcinogens, radiological or elevated biosafety-level materials) has explicit **PPE**, **engineering controls** (fume hood/BSC/glovebox), **incompatibilities**, and **waste neutralization/disposal**.
- [ ] Safety, ethics/IRB/IACUC, reagent-purity, and booking approvals are separated into `confirmation_items` (`blocking: true` when mandatory); `status` is honestly set (`needs_verification` / `partial` / `partial_with_conflicts`) whenever blocking confirmations or missing specs remain.
- [ ] `is_measured_future_response: false` and zero invented numeric yields when `has_historical_response_data: false`.
