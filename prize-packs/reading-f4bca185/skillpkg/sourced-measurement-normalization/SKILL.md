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

- **直接定位证据**：每条定量指标与关键结论必须绑定可验证的源文件与具体定位（页码/章节/段落/表号/图号/行号/`xpath`/`json_path`），关键数字与原话须可在对应源文件中直接核对。输出 `value` 用 JSON 原生数字并另存 `raw_value` 原字符串；locator 用结构化字段（`page`/`paragraph`/`table`/`row`/`json_path`/`line`/`lines`），不要塞进自由文本。
- **引文必须连续逐字**：`quote` 必须是源文件中的连续子串。JSON/表格只引包含该字段的**单行**（如 `"response_rate_pct": 43.75`）；确需跨行时改用 `quote_lines` 数组 + `json_path`，并标注 `quote_is_contiguous: false`，严禁把多行重构成一个伪 verbatim 字符串。
- **单位不得静默外推**：源文件没有单位词时，`unit` 只能标为推断并附 `unit_inferred: true` 与 `unit_basis`（写清推断依据和原文缺失），或把单位移入 `context` 并从 `unit` 删除。缺失来源不赋任何 `unit`，用 `value: null` + `raw_value: null` + `unreadable_or_missing_source`。
- **缺失文件不是路径**：被引用但快照中不存在的附录/附件，`file` 与 `path` 置 `null`，用 `label` + `declared_in` + `missing_status` 记录；不得写成看似可解析的 `sources/<name>`。
- **防跨源/跨段串味（No Context Bleed）**：严禁将正文叙述中的队列限定词、样本量或单位搬运到未出现该限定词的独立表格行或其他文献中。
- **缺失语义严守边界**：区分未检出（`not_detected`）、低于检出/定量限（`below_lod`/`below_loq`，附限值与脚注出处）、未报告（`not_reported`）、不适用（`not_applicable`）与待确认（`pending_clarification`）；缺失项数值保持空缺/`null`，**严禁**插补 `0` 或半检出限。
  `sample_size` 行不要重复写与 `value` 相同的 `denominator`；只有分母独立于样本量（如 per-protocol vs ITT）时才单列。

## 3. 精确清洗与标准化（`normalize.py`）

执行 `python3 /skills/weekly-skill/normalize.py input.json cleaned.json [--rules rules.json]`（Python 3.9+ 标准库，无第三方依赖）：

- **输入与可配置规则**：UTF-8 JSON（顶层 `case_id`、`rows`，每行含 `id`/`measure`/`value`/`unit`/`locale`/`source`/`location`/`context`，可选 `group_mark`）；`--rules` 支持 `aliases`、`metrics`（十进制线性换算系数与 `min`/`max`）及 `missing_markers`（记号 -> 原文含义与出处）。
- **精确保真**：JSON 数字经 `NumberToken` 原样保留指数与末尾零；按十进制精确乘法换算，原值、规则编号与系数写入 `changes`；非线性换算（如温标偏移）在外部显式记录公式与原文证据。
- **保守归并与行守恒**：完整身份（`source`/`location`/`context`/`measure`/`unit`）与数值均相同才归入 `duplicates`；同身份异值保留并记入 `conflicts`；异常行（未映射、未知单位、缺上下文、越界、声明缺值）分流至 `issues`；核验 `input_count == len(normalized) + len(duplicates) + len(issues)`。

## 4. 轻量契约友好核验（`scripts/reading_audit.py`）

将符合 `output_contract` 的最终 `result.json`（含 `case_id`、`status`、`sources`、`uncertainties`）写入 `/app/output` 前，执行三项确定性检查（兼容 `normalize.py` 输出与任意原生 `output_contract` 字段，不强加私有 schema；非阻塞，只有 error 才返回非零）：

```bash
python3 /skills/weekly-skill/scripts/reading_audit.py verify-citations --result /app/output/result.json --sources-dir /input/sources
python3 /skills/weekly-skill/scripts/reading_audit.py check-conflicts --claims /app/output/result.json
python3 /skills/weekly-skill/scripts/reading_audit.py verify-result --result /app/output/result.json
```

## 5. 诚实状态、派生值与去重

- `status` 取值：`complete`、`partial`、`insufficient_evidence`、`failed`。存在缺失/不可读材料、未映射字段、未知单位、声明缺失值或未解冲突时，`status` **必须**为 `partial` 或 `insufficient_evidence`，并在 `uncertainties` 中逐项写明原因、涉及条目与人工复核位置。
- **样本量口径如实标注**：正文只给一个臂的 n、另一臂 n 只来自表格时，分别绑定 claim id；总数是派生和，写入派生字段并注明 `derived_from`，不得写成原文报告值。
- **派生值单列**：总数、差值、相对增幅等源文件未打印的值，写入 `delta`/派生字段并注明 `derived_from` 的 claim id；不要把派生值伪装成原文值，也不要把它塞回 `value`。
- **canonical 去重**：原始数值/单位/定位只在 claims 保留一份；conflicts 只存派生差值与 `claim_ids`，uncertainties 与 synthesis 用 id 引用，不逐字重述同一组数字。每条变化写入 `changes`（规则、系数、影响），并保留 `synthesis` 与诚实 `partial`。
