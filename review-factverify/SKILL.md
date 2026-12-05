---
name: citation-fact-verification
description: Verify scientific claims against cited sources with deterministic claim-to-citation alignment, verbatim dual-source quotes, numeric/direction/scope fidelity checks, source reliability auditing, and honest partial-evidence reporting.
---

# 引用与事实核验（Citation & Fact Verification）

以 `/input/case.json`、题给 `task.md`、原稿及实际提供的参考文献/材料为唯一事实依据，绝不凭记忆或领域标签补造引文内容与数据。先读取 `case_id` 与 `output_contract`，清点原稿与可用参考文献；工作文件写入 `/app/work`，最终审查报告与 `result.json` 写入 `/app/output`。PDF 优先使用 `pdftotext -layout` 提取带换页符 `\f` 的 UTF-8 文本，保持页行可回查。

## 1. 核验流程与六类审查面

1. **材料清点与来源可靠性**：盘点原稿与所有可获取参考文献（SHA-256 与相对路径），显式标记缺失全文、仅摘要或不可解析文件。核查来源出版状态、版本差异（预印本 vs 正式版）、更正/撤稿记录及不存在/虚构文献；未见正式发表证据不得臆测已撤稿或已发表。
2. **逐条论断-引文对齐**：将原稿中每条带引用的事实或结论拆分为“原稿定位 + 逐字原稿摘录 + 目标引文 + 来源定位 + 逐字来源摘录”。定位须具体到 `page:P/line:A-B`、节、表、图或段落，禁止使用 `general`/`paper`/`全文` 等笼统定位；摘录须词元边界完整，严禁截断数字、正负号或单位。严格区分**引用存在**与**引用支持结论**。
3. **五档支持判定（严禁混用）**：
   - `supported`：引文原文完整支持论断的核心事实、数值、方向与适用范围。
   - `partially_supported`：引文仅支持部分内容，原稿存在过度外推、省略限定条件或范围夸大。
   - `contradicted`：引文原文与原稿陈述在结论方向、数值正负/量级或显著性上直接冲突。
   - `misattributed`：引用张冠李戴（结论来自其他文献、错引作者/年份/图表，或该文献根本未讨论该命题）。
   - `unverifiable_source_unavailable`：引文全文缺失、仅元数据可用或文件损坏无法核验；**严禁在来源不可获取时给出 `supported`、`partially_supported`、`contradicted` 或 `misattributed`**，亦严禁为缺失来源编造摘录。
4. **数值、方向与范围保真核查**：逐项比对原稿与来源（以及原稿摘要、正文、表格、图注内部）的样本量、效应量、正负号、数量级、单位、置信区间与显著性；识别引文扭曲、断章取义、二次转引失真、论证跳跃与学术规范问题（署名、重复发表、数据代码、伦理与利益冲突声明）。
5. **结构化定级与可操作修改**：每条问题须附精确原文定位、信号类型（`factual_error` / `insufficient_evidence` / `reporting_norm` / `suggestion`）、严重度（`critical` / `major` / `minor` / `suggestion`）、双源逐字摘录、判断依据与可操作修改建议（详见 `references/scorecard.md`）。

## 2. 确定性审计工具（Python 3.9+ 标准库）

输出最终 `result.json` 前，依次执行三项确定性门禁（均须退出码 `0`）：

```bash
# 1. 清点原稿与参考文献，计算 SHA-256 并显式标记缺失/不可获取文献
python3 /skills/weekly-skill/scripts/fact_verify_audit.py inventory \
  --root /app/work/materials --expected-refs /app/work/expected_refs.json \
  --output /app/output/inventory.json

# 2. 核验每条论断-引文核查记录：双源精确定位、词元边界安全逐字摘录、五档判定合法性、
#    拦截编造摘录，并禁止对缺失来源给出 supported/contradicted 等越界判定
python3 /skills/weekly-skill/scripts/fact_verify_audit.py verify-checks \
  --checks /app/work/checks.json --root /app/work/materials \
  --output /app/output/checks-audit.json

# 3. 核验最终 result.json 的 case_id、status、sources 与结构化分型 uncertainties；
#    只要存在任意不可获取的参考文献，强制要求 status 为 partial 且记录 source_unavailable
python3 /skills/weekly-skill/scripts/fact_verify_audit.py verify-result \
  --result /app/output/result.json --output /app/output/result-audit.json
```

## 3. 异常处理与交付边界

- 引文全文缺失、付费墙/权限不足、PDF 无法解析、OCR 失真、版本/撤稿信息无法确认时，一律标为 `unverifiable_source_unavailable`，将 `result.json` 的 `status` 设为 `partial`，并在结构化 `uncertainties` 中写明 `type`、`description` 与 `affected_items`，绝不凭空补齐结论。
- 无法在线核查撤稿或版本更新时，以 `type: "retraction_or_erratum_unverified"` 或 `type: "version_mismatch"` 如实记录不确定性。
- 尽早保存诚实的阶段性 `/app/output/result.json`（保留原 `output_contract` 顶层字段与 `case_id`）并逐步完善。
- 核验过程保持可复现：保留 `inventory.json`、`checks-audit.json` 与 `result-audit.json` 作为复核依据。
- 本 Skill 聚焦引用支持、事实来源可靠性、证据定位、数值一致性、论证链与学术规范审查，不负责论文润色、文献综述写作或替代作者数据分析。最小调用示例见 `example/` 与 `README.md`。
