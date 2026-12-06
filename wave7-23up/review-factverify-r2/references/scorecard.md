# Citation & Fact Verification Scorecard & Verdict Calibration (R2)

本参考表统一“引用与事实核验”审查的五档支持判定、结构化双坐标定位契约、缺失文献零编造路径规范、六类审查面、严重度分级与全字段结构化不确定性分型，并与 `scripts/fact_verify_audit.py` 的确定性门禁严格一致。

## 1. 五档引用支持判定（`verdict`，由 `verify-checks` 严格校验）

| 判定 (`verdict`) | 语义定义 | 来源可用性要求 | 典型触发场景 |
|---|---|---|---|
| `supported` | 引文原文完整支持原稿论断的核心事实、方向、数值与适用范围 | 必须可获取并附双源逐字摘录与双坐标定位 | 论断与来源数据、方向、限定条件一致 |
| `partially_supported` | 引文仅支持部分内容，原稿存在过度外推、省略限定条件或范围夸大 | 必须可获取并附双源逐字摘录与双坐标定位 | 原文仅针对体外实验，原稿推广为临床人群有效；省略亚组或剂量限制 |
| `contradicted` | 引文原文与原稿陈述在方向、正负号、数量级或统计显著性上直接冲突 | 必须可获取并附双源逐字摘录与双坐标定位 | 原文报告下降 12%，原稿写成上升 35%；原文不显著，原稿声称显著 |
| `misattributed` | 引文张冠李戴，或该文献根本未研究/未报告所引用命题 | 必须可获取并附双源逐字摘录与双坐标定位 | 错引作者/年份/文献编号；把二次转引观点错误归属到未提及该结论的文献 |
| `unverifiable_source_unavailable` | 引文全文不可获取、仅剩元数据/摘要不足以核验、或文件损坏无法读取 | `source_file`/`path` 必须为 `null`（文件不在输入快照中时） | 缺全文 PDF/TXT、付费墙阻断、仅提供 DOI 但无本地正文、OCR 不可读 |

> **零编造红线**：当参考文献文件不存在于输入快照中时，`source_file`（`checks.json`）与 `path`（`result.json` 的 `sources` 及 `missing_references`）**必须为 `null`**。严禁推测或编造不存在的文件名（如 `references/ref3_park2025.txt`），严禁给出前四档判定或编造 `source_quote` / `source_locator` / `sha256`。

## 2. 结构化双坐标定位对象（`manuscript_locator` / `source_locator`）

所有可用文档的定位必须为结构化 JSON 对象（禁止裸字符串），同时记录**印刷文档坐标**与**本地文本文件行坐标**，彻底杜绝将印刷页码（如 `Page 4, Line 1`）误标为纯文本文件第 1 页（`page:1/line:2`）：

- **格式 A（印刷页行型）**：`{"document_page": 4, "document_line": 1, "file_line": 3}`（可选 `file_page`、`section`）
- **格式 B（章节页行型）**：`{"section": "Results 3.1", "page": 4, "line": 1, "file_line": 3}`（可选 `file_page`）
- `file_line` 支持单行整数（如 `3`）或闭区间字符串（如 `"3-4"`），`verify-checks` 会在对应行窗口内执行词元边界安全的逐字匹配。

## 3. 六类审查面与严重度分级

1. **引用支持**：区分“引用存在”与“引用支持论断”；核查二次转引失真。
2. **事实来源可靠性**：区分同行评审正式版、预印本、会议摘要与二手综述；检查版本差异、更正、撤稿与虚构文献。
3. **证据定位**：双源结构化双坐标定位 + 词元边界完整逐字摘录。
4. **数值与统计一致性**：跨摘要、正文、表格、图注与参考文献核对样本量、正负号、量级、单位、置信区间与显著性。
5. **论证链完整性**：识别相关推因果、以偏概全、忽略阴性结果或缺少对照。
6. **学术规范**：署名、重复发表线索、数据/代码可用性、伦理审批与利益冲突披露。

- **缺陷信号类型（`signal_type`）**：`factual_error` | `insufficient_evidence` | `reporting_norm` | `suggestion`
- **缺陷严重度（`severity`）**：`critical`（核心结论被证伪/方向颠倒/虚构或已撤稿关键引文）| `major`（过度外推/张冠李戴/关键统计实质矛盾）| `minor`（次要偏差不改主结论）| `suggestion`（可选改进）

## 4. `sources` 与结构化 `uncertainties` 契约（由 `verify-result` 强制校验）

- **`sources` 条目**：可用文件必须含 `available: true`、可移植相对 `path`（无前导 `/`、`..` 或反斜杠）与经实测校验的 64 位小写十六进制 `sha256`；缺失文件必须为 `available: false`、`path: null`、`sha256: null`。
- **`uncertainties` 条目**：每条必须包含全部 6 个字段：
  `{id, type, severity, affected_items, description, resolution_needed}`
  - `id`：唯一非空标识（如 `UNC-01`）。
  - `type`：`source_unavailable` | `version_mismatch` | `retraction_or_erratum_unverified` | `ocr_or_parse_limit` | `ambiguous_citation` | `scope_limit` | `numeric_rounding_boundary` | `metadata_incomplete`。
  - `severity`：`blocking` | `high` | `medium` | `low`。
  - `affected_items`：非空字符串数组（列出受影响的检查项 ID 或文献标识，不编造不存在的文件路径）。
  - `description`：清晰说明不确定性事实与边界（≥8 字符）。
  - `resolution_needed`：明确解除不确定性所需的具体文件、数据或外部核查动作（≥8 字符）。
