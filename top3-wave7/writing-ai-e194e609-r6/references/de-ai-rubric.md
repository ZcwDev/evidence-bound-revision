# Scholarly De-AI & Invariant Protection Reference (R4)

## 1. AI-Style Structural Markers & Concrete Fixes (EN & ZH)

| Marker Class | Typical EN / ZH Traces | Structural Rewrite Action |
| --- | --- | --- |
| Empty openers & fillers | *It is worth noting that*, *delve into*, *underscore*, *pivotal*, *值得注意的是*, *需要强调的是*, *在……背景下* | Delete opener entirely; front the concrete experimental subject, method, or empirical finding. |
| Summary & value padding | *In summary*, *In conclusion*, *promises transformative insights*, *综上所述*, *丰富了理论宝库*, *前瞻性与完备性* | Cut without replacement; close on the actual empirical boundary, acceptance gate, or limitation. |
| Formulaic syntax & triads | *Not only X, but also Y*, *Firstly... secondly... thirdly*, stacked *Furthermore,* / *Moreover,* / *Additionally,*, *不仅……而且*, *其一……其二……其三* | Dissolve into natural prose using causal/contrastive subordination rather than mechanical enumeration. |
| Participle & formulaic tail-clauses | *..., highlighting/underscoring/demonstrating/paving the way...*, *……，从而实现了……*, *……，进而为……提供了……* | Cut empty evaluative tails; promote substantive findings into a crisp standalone sentence or tight relative clause. |
| Inflated nominalizations | *utilization of*, *conduct an investigation of*, *进行了系统比对*, *实现了显著提升* | Convert to concrete actor + verb (*used*, *investigated*, *compared against null models*). |
| Flat cadence (low burstiness) | 3+ consecutive sentences of nearly identical length (CV < 0.25) or repeated openers | Pair a short anchor claim (8–14 words) with a developed evidence/condition sentence (22–32 words; target CV ≥ 0.25). |

## 2. Locked Invariants (Zero-Drift Rules)

1. **Numbers, compound units & exponents**: Preserve exact digits (`0.042`, not `0.04`; `12.7%`, not `13%`), compound units and exponents (`150 mA cm^-2`, `3.5 mm`, `1.2 × 10^-3 m s^-1`), sample sizes (`n = 48`), CIs (`95% CI [1.2, 3.4]`), and exception subgroups.
2. **Citations and attribution**: Keep every citation key (`[1]`, `(Chen et al., 2022)`) anchored to the exact clause/proposition it supports; never migrate a citation to another claim or fabricate one.
3. **Negation polarity & scope**: Preserve `no significant`, `cannot`, `did not`, `未见`, `尚未`, `不构成因果`, `不宜推广`. Dropping or narrowing negation flips the scientific claim.
4. **Normative modals vs plans**: Keep obligation (`must`, `shall`, `required`, `必须`, `方可`) distinct from future plans (`will`, `planned`, `拟开展`, `待冻结`). Never weaken `must` to `will`.
5. **Research status & boundaries**: Keep planned work, constructed examples, self-reports, and observed results strictly separated; never upgrade correlation to causation or generalize beyond stated scope.
6. **DOCX scope & checklist language**: Edit ONLY numbered targets (`E01..E0N`) across body and `w:tbl` tables using yellow highlights and `word/comments.xml` as directives; leave unnumbered paragraphs untouched; keep `fidelity_checklist` in the same language as `replacement_text`.
7. **Source conflicts**: Never silently pick one value when a source contradicts itself; log both spans in `uncertainties[]`.
