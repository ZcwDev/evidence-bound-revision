# Citation & Fact Verification Scorecard & Distortion Taxonomy (R3)

本参考表定义 `citation-fact-verification`（R3）的原子化论断拆解规范、五档判定与细微失真分型、基于原文摘录的精准替换建议规范、双坐标定位标准及六类审查面严重度校准，与 `/skills/weekly-skill/scripts/fact_verify_audit.py` 保持一致。

## 1. 原子化论断拆解（Atomic Claim Decomposition）

当原稿单句同时包含多个可核验命题（例如同时陈述数值、方向、显著性、人群范围与引文来源）时，必须拆分为独立的原子子论断（`sub_claims`），防止“半真半假”的复合句掩盖关键错误：

| 拆解维度 (`claim_dimension`) | 核查核心 | 典型隐藏缺陷 |
|---|---|---|
| `numerical_value` | 精确数值、样本量 `n`、单位、SD/IQR/CI、四舍五入 | 样本量写错、单位换算错、把 SD 误写为 SE、把区间边界截断 |
| `direction_effect_size` | 正负号、上升/下降、倍数变化、相对风险 vs 绝对风险 | 下降写成上升、把 50% 相对风险降低写成 50 个百分点绝对降低 |
| `statistical_significance` | `p` 值、95% CI 是否跨越零/1、多重检验校正、事后分析 | `p = 0.12` 写成显著、忽略多重比较后不再显著、把趋势当显著 |
| `population_scope` | 物种/体外/动物/人体、亚组 vs 总体、剂量/时长/条件 | 体外实验推演为临床可用、仅在女性亚组有效却宣称全人群有效 |
| `citation_attribution` | 作者/年份/期刊/图表归属、一手实验 vs 二次转引综述 | 张冠李戴错引文献、引文根本未讨论该命题、二次转引逐级失真 |

## 2. 五档判定（`verdict`）与细微失真分型（`distortion_type`）

| 判定 (`verdict`) | 细微失真子类 (`distortion_type`) | 典型判定准则 |
|---|---|---|
| `supported` | — | 引文原文在数值、方向、显著性、适用范围与归属五个维度均完整支持原稿子论断 |
| `partially_supported` | `overgeneralized_scope` / `subgroup_as_overall` / `relative_vs_absolute_risk` / `omitted_qualifier` / `correlation_as_causation` / `secondary_citation_drift` | 引文仅支持部分事实，原稿存在范围外推、以亚组代总体、相对/绝对风险混淆、省略限定条件、相关推因果或二次转引漂移 |
| `contradicted` | `reversed_direction_sign` / `wrong_number_or_unit` / `opposite_conclusion` / `significance_inversion` / `internal_numeric_inconsistency` | 引文原文（或稿件内部摘要/正文/图表）与原稿论断在方向、正负号、数值、单位、显著性或核心结论上直接冲突 |
| `misattributed_citation` | `wrong_paper_cited` / `claim_absent_from_source` / `wrong_author_year_or_figure` / `secondary_source_misattribution` | 错引作者/年份/图表，或所引文献实际并未研究/提及该论断（旧别名 `misattributed` 同样兼容） |
| `unverifiable_source_unavailable` | `fulltext_missing` / `abstract_only_insufficient` / `ocr_or_parse_failed` / `retraction_or_version_unverified` | 全文缺失、仅摘要不足以核验或文件损坏；**缺失文献 `path`/`source_file` 必须为 `null`，严禁编造文件名、摘录或定位** |

## 3. 基于已核验原文摘录的改写规范（Quote-Grounded Revision）

每一条非 `supported` 子论断除给出 `revision_guidance`（修改方向与理由）外，应提供可直接落地的 **`replacement_text`**：
- **可用文献缺陷（`partially_supported` / `contradicted` / `misattributed_citation`）**：`replacement_text` 中的每个数值、方向词、显著性与限定条件均须直接锚定到已核验的 `source_quote`（例如：原文为 `"Under high salinity (500 mM NaCl), membrane permeability showed a 12% decrease relative to baseline (p = 0.004, n = 18)"`，则 `replacement_text` 应精确写为 `"Patel et al. (2022) reported a 12% decrease in membrane permeability under 500 mM NaCl (p = 0.004, n = 18)."`）。
- **缺失文献（`unverifiable_source_unavailable`）**：给出保守限定或移除未核验强断言的替换句，并在 `uncertainties` 中写明解除阻塞所需全文或 DOI 核查步骤。

## 4. 双坐标定位与原生契约兼容原则

- **推荐结构化双坐标对象**：`{"document_page": 4, "document_line": 1, "file_line": 3}` 或 `{"section": "Results 3.1", "page": 4, "line": 1, "file_line": 3}`（`file_line` 支持整数或区间如 `"3-4"`），分离印刷页行与文本文件行号，杜绝将印刷页误标为第 1 页行号。
- **原生契约兼容**：`fact_verify_audit.py` 默认非阻塞（退出码 `0`），同时接受相对路径与 `/input/...` 路径，兼容对象或纯字符串形态的 `sources`/`uncertainties`；但会严格在 `errors` 中拦截编造摘录、缺失文献编造路径、`supported` 判定与数值/方向/显著性证据矛盾及 SHA-256 不一致。

## 5. 六类审查面与严重度分级

1. **事实核验**（来源真实性、版本/预印本差异、更正/撤稿线索）
2. **引用支持**（引用存在 vs 引用支持、原子子论断对齐、二次转引链）
3. **方法设计**（对照、样本量、实验边界与适用条件一致性）
4. **统计报告**（摘要/正文/表格/图注数字、`p` 值、CI、相对/绝对风险一致性）
5. **论证链**（相关推因果、以偏概全、结论跳跃、忽略阴性结果）
6. **学术规范**（署名、重复发表、数据/代码可用性、伦理与利益冲突声明）

- **`signal_type`**：`factual_error` | `insufficient_evidence` | `reporting_norm` | `suggestion`
- **`severity`**：`critical`（核心结论被证伪/方向颠倒/虚构或撤稿关键引文）| `major`（过度外推/亚组代总体/张冠李戴/关键统计矛盾）| `minor`（次要表述偏差不改主结论）| `suggestion`（可选优化）
