---
name: sourced-measurement-normalization
description: Deep scientific literature reading, structured multi-level synthesis, and exact decimal measurement cleaning with locator-grounded citations, cross-paper contradiction resolution, and contract-friendly deterministic auditing. Use when reading research papers, synthesizing quantitative evidence, cleaning literature extraction tables, or verifying citation-backed outputs.
---

# 科研文献深度阅读、数据标准化与证据核验

## 1. 契约优先与多层次科学阅读框架

1. **先读原文与契约**：完整读取 `/input/case.json`、`task.md`、`output_contract` 及全部原始文献（PDF/正文/XML/JSON/表格），**严禁**按文件名或标题臆测内容，**严禁**修改或违背任务原生 `output_contract` 字段结构。
2. **多层次科学综合（Multi-Level Synthesis）**：对每篇文献及跨文献问题，系统提取并结构化以下五个层次：
   - **研究问题与设计**：明确核心科学问题、研究类型（RCT/队列/回顾性/基准评测/仿真）与假设边界，严禁将观察性关联外推为因果结论。
   - **方法与实验设置**：记录数据集/队列、样本量 `n`、统计分母、关键超参/剂量/时间窗口及**对照基线（baseline）**；凡声称“提升/优于”，必须同时给出基线数值与对照条件。
   - **定量核心发现**：保留精确数字、原始单位、误差/置信区间/p 值与原始记法（含有效数字与真实零值 `0`/`0.0`），不混用不同数据集或不同分母的指标。
   - **局限性剖析**：明确区分**作者自述局限**与**未明示方法学局限**（如小样本、缺失基线、分母不可比、数据泄漏、外推风险、未报告缺值）。
   - **跨文献对比与冲突裁决**：先按 `(subject, measure, context, denominator, unit)` 判断是否同条件；不同实验条件分列比较，同条件跨源/跨表矛盾全部保留并写入 `uncertainties`，禁止静默取舍；更正公告（erratum）须明确作用范围并保留历史原值溯源。

## 2. 逐项定位溯源与防串味

- **直接定位证据**：每条定量指标与关键结论必须绑定可验证的源文件与具体定位（页码/章节/段落/表号/图号/行号/`xpath`/`json_path`，接受论文原生定位，不编造虚假行号），关键数字与原话须可在对应源文件中直接核对。
- **防跨源/跨段串味（No Context Bleed）**：严禁将正文叙述中的队列限定词、样本量或单位搬运到未出现该限定词的独立表格行或其他文献中。
- **缺失语义严守边界**：区分未检出（`not_detected`）、低于检出/定量限（`below_lod`/`below_loq`，附限值与脚注出处）、未报告（`not_reported`）、不适用（`not_applicable`）与待确认（`pending_clarification`）；缺失项数值保持空缺/`null`，**严禁**插补 `0` 或半检出限。

## 3. 精确清洗与标准化（`normalize.py`）

执行 `python3 normalize.py input.json cleaned.json [--rules rules.json]`（Python 3.9+ 标准库，无第三方依赖）：

- **输入与可配置规则**：UTF-8 JSON（顶层 `case_id`、`rows`，每行含 `id`/`measure`/`value`/`unit`/`locale`/`source`/`location`/`context`，可选 `group_mark`）；`--rules` 支持 `aliases`、`metrics`（十进制线性换算系数与 `min`/`max`）及 `missing_markers`（记号 -> 原文含义与出处）。
- **精确保真**：JSON 数字经 `NumberToken` 原样保留指数与末尾零；按十进制精确乘法换算，原值、规则编号与系数写入 `changes`；非线性换算（如温标偏移）在外部显式记录公式与原文证据。
- **保守归并与行守恒**：完整身份（`source`/`location`/`context`/`measure`/`unit`）与数值均相同才归入 `duplicates`；同身份异值保留并记入 `conflicts`；异常行（未映射、未知单位、缺上下文、越界、声明缺值）分流至 `issues`；核验 `input_count == len(normalized) + len(duplicates) + len(issues)`。

## 4. 轻量契约友好核验（`scripts/reading_audit.py`）

将符合 `output_contract` 的最终 `result.json`（含 `case_id`、`status`、`sources`、`uncertainties`）写入 `/app/output` 前，执行三项确定性检查（兼容 `normalize.py` 输出与任意原生 `output_contract` 字段，不强加私有 schema）：

```bash
# 1) 核验源文件存在性、定位完整性、逐字引文、数值/单位漂移（含 %/fraction 百倍漂移）及因果过度外推/串味提示
python3 /skills/weekly-skill/scripts/reading_audit.py verify-citations --result /app/output/result.json --sources-dir /input/sources

# 2) 按分母与条件检测跨文献/跨表数值冲突、静默裁决及缺失基线对比提示，确保未解冲突写入 uncertainties
python3 /skills/weekly-skill/scripts/reading_audit.py check-conflicts --claims /app/output/result.json

# 3) 校验 case_id/status/sources/uncertainties、行守恒、禁止缺值插补及诚实状态降级
python3 /skills/weekly-skill/scripts/reading_audit.py verify-result --result /app/output/result.json
```

## 5. 诚实状态与异常处理

- `status` 取值：`complete`、`partial`、`insufficient_evidence`、`failed`。
- 存在缺失/不可读材料、未映射字段、未知单位、声明缺失值或未解冲突时，`status` **必须**为 `partial` 或 `insufficient_evidence`，并在 `uncertainties` 中逐项写明原因、涉及条目与人工复核位置。
- 完整方法、规则库模板、脏数据模式与自查清单见 [README.md](README.md)、[references/scorecard.md](references/scorecard.md) 与 [example/](example/README.md)。
