# Citation & Fact Verification Scorecard & Verdict Calibration

本参考表统一“引用与事实核验”审查的五档支持判定、六类题集审查面、数值/方向/范围保真核查、来源可靠性分级、严重度校准与结构化不确定性分型，并与 `scripts/fact_verify_audit.py` 的确定性门禁保持一致。

## 1. 五档引用支持判定（`verdict`，由 `verify-checks` 严格校验）

| 判定 (`verdict`) | 语义定义 | 来源可用性要求 | 典型触发场景 |
|---|---|---|---|
| `supported` | 引文原文完整支持原稿论断的核心事实、方向、数值与适用范围 | 必须可获取并附双源逐字摘录 | 论断与来源数据、方向、限定条件一致 |
| `partially_supported` | 引文仅支持部分内容，原稿存在过度外推、省略限定条件或范围夸大 | 必须可获取并附双源逐字摘录 | 原文仅针对小鼠模型，原稿推广为临床人群有效；省略亚组或剂量限制 |
| `contradicted` | 引文原文与原稿陈述在方向、正负号、数量级或统计显著性上直接冲突 | 必须可获取并附双源逐字摘录 | 原文报告下降 12%，原稿写成上升 35%；原文不显著，原稿声称显著 |
| `misattributed` | 引文张冠李戴，或该文献根本未研究/未报告所引用命题 | 必须可获取并附双源逐字摘录 | 错引作者/年份/文献编号；把二次转引观点错误归属到未提及该结论的文献 |
| `unverifiable_source_unavailable` | 引文全文不可获取、仅剩元数据/摘要不足以核验、或文件损坏无法读取 | 来源不可获取（或明确不可用原因） | 缺全文 PDF/TXT、付费墙阻断、仅提供 DOI 但无本地正文、OCR 不可读 |

> 严禁在参考文献不可获取时给出 `supported`、`partially_supported`、`contradicted` 或 `misattributed`，也严禁为不可获取来源编造 `source_quote`。

## 2. 六类审查面与数值/方向/范围保真清单

1. **引用支持**：区分“引用真实存在”与“引用支持论断”；核查二次转引是否失真。
2. **事实来源可靠性**：区分同行评审正式版、预印本（preprint）、会议摘要与二手综述；检查版本差异、更正（erratum/corrigendum）、撤稿（retraction）及虚构/不存在文献。
3. **证据定位**：每条核验必须提供双源精确定位（如 `page:P/line:A-B`、`Section 3.2`、`Table 2`、`Fig. 1`、`第3页第2段`），拒绝 `general`、`paper`、`全文` 等笼统定位。
4. **数值与统计一致性**：核对正文、摘要、表格、图注及参考文献之间的样本量、正负号、数量级、单位、百分比分母、置信区间与显著性。
5. **论证链完整性**：识别从相关到因果的跳跃、以偏概全、忽略阴性结果或缺少对照的推断。
6. **学术规范**：核查署名、重复发表线索、数据与代码可用性声明、伦理审批与利益冲突披露。

## 3. 信号类型与严重度分级

- **信号类型（`signal_type`）**：
  - `factual_error`：经原稿与来源原文核实存在明确事实、数值、方向或引文归属错误。
  - `insufficient_evidence`：引文全文缺失、仅摘要或关键参数未报告，无法证实论断。
  - `reporting_norm`：引文格式、版本标注、数据/代码或伦理声明不符合学术规范。
  - `suggestion`：不影响事实成立的可选表达完善建议。
- **严重度（`severity`）**：
  - `critical`：核心结论被来源直接证伪、引文虚构/已撤稿且支撑主结论、或关键主结果数值方向颠倒。
  - `major`：关键论断过度外推（`partially_supported`）、重要引文张冠李戴（`misattributed`）或关键统计数字存在实质矛盾。
  - `minor`：次要背景引文存在局部偏差、范围表述略宽或定位/格式不规范，不改变主结论。
  - `suggestion`：可选改进建议。

## 4. 结构化不确定性分型（`uncertainties`，由 `verify-result` 强制校验）

每条不确定性记录必须为结构化 JSON 对象，包含 `type`、`description` 与 `affected_items`：

- `source_unavailable`：引文全文或必需对照材料缺失/不可访问（触发 `status: "partial"` 强制门禁）。
- `version_mismatch`：预印本与正式出版版本或修订版存在未确认差异。
- `retraction_or_erratum_unverified`：当前离线环境无法确认外部撤稿或更正状态。
- `ocr_or_parse_limit`：扫描件 OCR 质量差或图表/公式无法精确解析。
- `ambiguous_citation`：原稿引文标注歧义（如同一句堆叠多篇文献且未指明对应关系）。
- `scope_limit`：仅核查指定章节或样本，未覆盖全部参考文献。
- `numeric_rounding_boundary`：四舍五入贴近边界，无法仅凭报告精度断言错误。
- `metadata_incomplete`：缺少 DOI、页码、出版年份等元数据。
