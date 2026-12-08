---
name: experimental-protocol-gen-opt
description: Generate, compare, and iteratively optimize source-grounded, executable, peer-reviewable experimental protocols with exact stoichiometry/dilution and prospective schedule-cost arithmetic, matched controls, biological-vs-technical replication, 3 versioned candidate plans, QC/safety gates, and deterministic verification.
---

# Experimental Protocol Generation & Optimization

Read `/input/case.json`, `task.md`, and all actual input files (PDF/CSV/JSON/text) before designing—never infer specs from labels. Preserve exact `case_id` and every native `output_contract` field in `/app/output/result.json` (staging intermediates in `/app/work`). Treat organizer resource/price/booking contracts as prospective planning scenarios (`prospective_only: true`, `is_measured_future_response: false`)—never claim executed lab runs, vendor quotes, safety approvals, or measured future responses.

## 1. Hypotheses, Variables & Replication Rigor
- Translate research objectives into testable hypotheses (`H0`/`H1` or quantitative acceptance target) with explicit operational definitions, readout instruments, units, and finite value domains.
- Separate **independent (manipulated)**, **dependent (response)**, **controlled (held constant)**, and **confounding/nuisance** variables; state how each confounder is blocked, randomized, or measured.
- Distinguish **biological replicates** (`n_bio`, independent experimental units) from **technical replicates** (`n_tech`, repeated assays on the same unit). Never conflate `n_tech` with `n_bio` or claim statistical inference from `n_bio = 1`; justify sample size/power and specify randomization and blinding where applicable.

## 2. Controls Matched to Confounders
- Design a complete control set—**positive**, **negative**, **blank**, **vehicle/solvent**, **sham**, or **dose-gradient**—matched to the objective and assay modality (never a single bare blank when treatments/reagents introduce confounders).
- For every control, state the exact confounder or failure mode it rules out (e.g., solvent toxicity, reagent degradation, instrument drift, false positives/negatives) and its quantitative pass criterion.
- Enforce a uniform control replication floor of **`n_tech >= 3`** on ALL controls (blank, negative, positive, autohydrolysis, spike-recovery) across EVERY protocol version (`v1`, `v2`, `v3`).

## 3. Executable Steps, Equipment, Stoichiometry & Units
- Bind every step to concrete equipment models/operating ranges, consumable specs, and reagents (concentration/molarity, mass, volume, purity/grade, temperature, duration, pH/atmosphere). Explicitly tag items as **substitutable** (with approved equivalents) or **non-substitutable**.
- Ban vague non-executable wording (`"incubate briefly"`, `"add appropriate amount"`, `"适量"`, `"注意安全"`). Every step must carry numeric parameters and units.
- Verify all reagent math numerically: dilution conservation (`C1 * V1 = C2 * V2`, stock + diluent = final volume), mass/molar conversions (`g/L = M * MW`), and centrifugation reproducibility—always report **RCF (`× g`)** or pair `RPM` with `rotor_radius_cm` (`RCF = 1.118e-5 * r_cm * RPM^2`).
- Carry units through every product: `mass = C × V` with an explicit conversion (`1000 µg/mL × 5.0 mL = 5000 µg`; convert µL→mL before multiplying), and publish a **global volume ledger** per serial series (`Σ stock + Σ diluent = Σ retained + Σ transferred`). Prefer ≥100 µL transfers and show gravimetric mass for solid stocks (`m = M × MW × V`).
- **Downstream stock-volume sufficiency**: Verify every prepared stock/working solution's `available_volume_uL` covers total downstream multi-plate demand across `v1`/`v2`/`v3` with **`>= 10%` pipetting dead-volume overage** (`available_volume_uL >= 1.10 × total_demand_uL`), OR explicitly declare `fresh_per_plate: true` with exact per-batch mass and volume.
- **Biochemical & matrix compatibility**: Audit buffer–enzyme–substrate side-reactions (e.g., nucleophilic buffer transphosphorylation, chelator–metal cofactor interference, solvent/pH precipitation) and record explicit mitigations or buffer substitutions.
- Intersect equipment, material, and safety bounds into finite **effective parameter domains** `[eff_min, eff_max]` with provenance (`equipment_manual`, `pilot_experiment`, `literature`, `organizer_contract`) and out-of-range recovery actions. If `eff_min > eff_max`, declare `infeasible_domain` instead of claiming a feasible optimum.

## 4. Prospective Schedule/Cost & 3 Versioned Candidate Plans
- Produce **3 distinct versioned candidate plans** (`v1`, `v2`, `v3`) per case (e.g., baseline/low-cost, balanced replicated Pareto, bottleneck-optimized/high-sensitivity) when designing or revising plans, each with unique `plan_id`/`version`.
- Document concrete **optimization rationale** in `change_records`: identify the baseline bottleneck or failure mode, list exact before/after parameter deltas, and quantify trade-offs across cost, wall-clock time, statistical power, and risk.
- Compute exact real arithmetic from the organizer's prospective resource/price/booking contract:
  - `total_runs = design_points * replicates_per_point + control_runs + confirmation_runs + contingency_runs`
  - `batches = ceil(total_runs / parallel_slots)`, `machine_hours = setup_hours + total_runs * hours_per_run`, `wall_hours = setup_hours + batches * hours_per_run`
  - `total_cost = fixed_booking_fee + machine_hours * machine_cost_per_hour + total_runs * consumable_cost_per_run`
- Enforce hard budget/time caps; flag conflicts honestly if no candidate satisfies all caps simultaneously.
- For plate/rack/slot-limited assays, give **every plate an itemized well map** (`samples × n_tech + standards + controls + blanks + edge moat`, with coordinates) whose counts sum exactly to the declared total and stay ≤ capacity; reconcile every count, ID list, and item number quoted in summaries, `result.json`, and `confirmation_items`.
- Prefer **1-batch-per-plate symmetric layouts** when feasible within budget; if batches span multiple plates, require an explicit **inter-plate drift-bridge justification** (e.g., shared anchor standards per plate). Keep `result.json` concise by defining shared reagent, equipment, and EHS specs once at top level and referencing them across plans rather than duplicating identical blocks inside every plan object.

## 5. QC Checkpoints, Failure Modes, Safety & Epistemic Gates
- Embed quantitative **QC checkpoints** with go/no-go acceptance criteria, stop-loss triggers, and fallback paths for key failure modes (contamination, no signal, high CV/poor reproducibility, insufficient sample, reagent stockout, instrument booking conflict).
- For any hazardous agent/reagent (corrosive acids/bases, acute-toxicity or reactive reagents, air/moisture-sensitive materials, strong oxidizers, mutagens/carcinogens, radiological or elevated biosafety-level materials), specify concrete **PPE**, **engineering controls** (fume hood/BSC/glovebox), **chemical incompatibilities**, and **waste neutralization/disposal**—never substitute generic warnings.
- Separate unresolved safety, ethics/IRB/IACUC, reagent-purity, or equipment-availability gates into `confirmation_items` (`blocking: true` when pre-execution approval is mandatory). Never fabricate missing instrument specs, supplier quotes, or ungrounded predicted yields (`has_historical_response_data: false` -> no invented numeric gains).
- Set honest `status` (`needs_verification`, `partial`, `partial_with_conflicts`, or `insufficient_evidence` whenever blocking confirmations, missing specs, or constraint conflicts remain; reserve `complete` only when all gates pass). Separate missing materials, unresolvable judgments, and execution failures explicitly.

## 6. Deterministic Audit CLI (Python 3.9+ Stdlib)
Run `/skills/weekly-skill/scripts/protocol_audit.py` (non-blocking by default—exits `0` with structured `errors`/`warnings` JSON; pass `--strict` to exit `1` on hard scientific/safety/math errors):

```bash
python3 /skills/weekly-skill/scripts/protocol_audit.py inventory /input -o /app/work/inventory.json
python3 /skills/weekly-skill/scripts/protocol_audit.py calc-check /app/output/result.json -o /app/work/calc-audit.json
python3 /skills/weekly-skill/scripts/protocol_audit.py verify /app/output/result.json --contract /input/case.json -o /app/work/verify-audit.json
```

See `references/rubric_checklist.md` for the 6-element peer-review checklist and `example/` for a minimal synthetic 3-version protocol schema (illustrative only; never treat as formal case output).
