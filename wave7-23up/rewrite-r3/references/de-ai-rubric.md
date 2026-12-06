# Scholarly De-AI & Invariant Protection Reference

## 1. AI-Style Markers & Structural Fixes

| Marker Class | Typical EN / ZH Traces | Structural Rewrite Action |
| --- | --- | --- |
| Cliché & filler openers | *It is worth noting that*, *delve into*, *underscore*, *pivotal*, *值得注意的是*, *需要强调的是* | Delete opener entirely; start with the concrete study object, method, or empirical finding. |
| Summary & value padding | *In conclusion*, *promises transformative insights*, *综上所述*, *丰富了理论宝库*, *强有力支撑* | Cut without replacement; end on the actual empirical boundary, acceptance gate, or limitation. |
| Template triads & transitions | *Firstly... secondly... thirdly*, *Furthermore,* / *Moreover,* on consecutive sentences, *其一……其二……其三* | Merge into natural, varied prose using logical subordination instead of mechanical enumeration. |
| Inflated nominalizations | *utilization of*, *conduct an investigation of*, *进行了系统比对*, *实现了显著提升* | Convert to concrete verb-led clauses (*used*, *investigated*, *compared against null models*). |
| Uniform cadence (low burstiness) | 3+ consecutive sentences of nearly identical length (burstiness CV < 0.25) or identical openers | Combine redundant clauses and pair a concise claim sentence with a longer evidence/condition sentence (target CV ≥ 0.25). |

## 2. Locked Invariants (Zero-Drift Rules)

1. **Numbers, units, and statistics**: Keep exact digits (`0.042`, not `0.04`; `12.7%`, not `13%`), sample sizes (`n = 48`), units (`mm`, `kW`), confidence intervals (`95% CI [1.2, 3.4]`), and exception subgroups.
2. **Citations and attribution**: Preserve every citation key (`[1]`, `(Smith et al., 2021)`) attached to the exact proposition it supports; never migrate a citation to a different claim or invent one.
3. **Negation polarity & scope**: Preserve `no significant`, `cannot`, `did not`, `未见`, `尚未`, `不构成因果`, `不宜推广`. Removing a negation or narrowing its scope flips the scientific claim.
4. **Normative modals vs plans**: Keep obligation/necessity (`must`, `shall`, `required`, `必须`, `方可`) distinct from future plans (`will`, `planned`, `拟开展`, `待冻结`). Never weaken `must` to `will`.
5. **Research status**: Keep planned work, constructed examples, self-reports, and observed results strictly separated; never rewrite a plan or hypothetical example as completed research.
6. **Ambiguous or conflicting sources**: Do not silently resolve contradictions in the source manuscript; record them in `uncertainties[]` (`id`, `severity`, `location`, `description`, `action`).
