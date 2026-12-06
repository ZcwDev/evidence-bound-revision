---
name: citation-fact-verification
description: Verify scientific claims against cited sources with structured dual-locator evidence, verbatim dual-source quotes, strict no-invented-path rules for missing references, verified SHA-256 source manifests, and actionable typed uncertainties.
---

# 引用与事实核验（Citation & Fact Verification）

以 `/input/case.json`、题给 `task.md`、原稿及实际提供的参考文献为唯一事实依据，绝不凭记忆或领域标签补造引文内容与数据。先读取 `case_id` 与 `output_contract`，清点原稿与可用文献；中间文件写入 `/app/work`，最终报告与 `result.json` 写入 `/app/output`。PDF 优先用 `pdftotext -layout` 提取带换页符 `\f` 的 UTF-8 文本。

## 1. 核验流程与六类审查面

1. **材料清点与真实路径约束**：盘点原稿与全部可获取参考文献，记录**可移植相对路径**与 **64 位小写十六进制 SHA-256**。若参考文献不在输入快照中，`path`/`source_file` **必须为 `null`**，**严禁编造或推测不存在的文件名**（如 `references/ref3_park2025.txt`）。同步核查出版状态、预印本/正式版差异及更正/撤稿线索。
2. **结构化双坐标定位与逐字摘录**：每条论断-引文核查均须提供双源逐字摘录（词元边界完整，不截断数字、正负号与单位）及**结构化双坐标定位对象**：`{document_page, document_line, file_line}` 或 `{section, page, line, file_line}`（可选 `file_page`）。严禁将印刷页码（如 `Page 4, Line 1`）与纯文本文件的第 1 页行号混用，亦禁止使用裸字符串或 `general`/`全文` 等笼统定位。
3. **五档支持判定（严禁混用）**：
   - `supported`：引文原文完整支持原稿论断的核心事实、数值、方向与适用范围。
   - `partially_supported`：引文仅支持部分内容，原稿存在过度外推、省略限定条件或范围夸大。
   - `contradicted`：引文原文与原稿陈述在方向、正负号、数量级或统计显著性上直接冲突。
   - `misattributed`：引用张冠李戴（错引作者/年份/图表，或该文献根本未讨论所引用命题）。
   - `unverifiable_source_unavailable`：引文全文缺失、仅元数据/摘要不足或文件损坏；**严禁对不可获取来源给出前四档判定、编造 `source_quote`/`source_locator` 或编造文件名**。
4. **数值、方向与范围保真核查**：跨摘要、正文、表格、图注与参考文献比对样本量、效应量、正负号、数量级、单位、置信区间与显著性；识别引文扭曲、二次转引失真、论证跳跃及学术规范问题（署名、重复发表、数据代码、伦理与利益冲突）。
5. **结构化定级与可操作修改**：每条缺陷须附信号类型（`factual_error`/`insufficient_evidence`/`reporting_norm`/`suggestion`）、严重度（`critical`/`major`/`minor`/`suggestion`）、双源逐字摘录、判断依据与可操作修改建议（详见 `references/scorecard.md`）。

## 2. 确定性审计工具（Python 3.9+ 标准库）

输出最终 `result.json` 前，依次执行三项确定性门禁（均须退出码 `0`）：

```bash
# 1. 清点原稿与可用参考文献，计算 SHA-256；缺失文献显式输出 path: null
python3 /skills/weekly-skill/scripts/fact_verify_audit.py inventory \
  --root /app/work/materials --expected-refs /app/work/expected_refs.json \
  --output /app/output/inventory.json

# 2. 校验结构化双坐标定位、词元边界安全双源摘录、五档判定，拦截缺失来源编造路径/摘录
python3 /skills/weekly-skill/scripts/fact_verify_audit.py verify-checks \
  --checks /app/work/checks.json --root /app/work/materials \
  --output /app/output/checks-audit.json

# 3. 校验 result.json：便携相对路径 + 64-hex SHA-256、缺失来源 path=null、
#    全字段结构化 uncertainties（含 severity 与 resolution_needed）及 partial 门禁
python3 /skills/weekly-skill/scripts/fact_verify_audit.py verify-result \
  --result /app/output/result.json --root /app/work/materials \
  --output /app/output/result-audit.json
```

## 3. 异常处理与交付边界

- 任意参考文献缺失、不可访问或不可解析时，对应条目须标 `unverifiable_source_unavailable` 且 `source_file`/`path` 为 `null`；`result.json` 的 `status` 必须设为 `partial` 并记录 `type: "source_unavailable"`。
- `sources` 仅使用可移植相对路径（禁止绝对路径与 `..`），全部可用文件须附经实测校验的 64 位小写十六进制 `sha256`，不可获取来源的 `path` 与 `sha256` 均为 `null`。
- `uncertainties` 每条必须为 `{id, type, severity, affected_items, description, resolution_needed}`，其中 `severity` 取 `blocking|high|medium|low`，`resolution_needed` 写明解除阻塞所需具体材料或核验动作。
- 无法在线核查撤稿或版本差异时，以 `retraction_or_erratum_unverified` 或 `version_mismatch` 如实记录；尽早落盘诚实的阶段性 `/app/output/result.json`（保留原 `output_contract` 字段与 `case_id`）。
- 保留 `inventory.json`、`checks-audit.json` 与 `result-audit.json` 供复核；本 Skill 聚焦引用支持、事实可靠性、双坐标证据定位、数值一致与学术规范审查，不负责论文润色、综述写作或替代数据分析。
- 最小调用示例与端到端命令见 `example/` 与 `README.md`，判定细则见 `references/scorecard.md`。
