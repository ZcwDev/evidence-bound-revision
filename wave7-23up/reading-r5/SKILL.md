---
name: sourced-measurement-normalization
description: Clean and standardize numeric measurements from scientific literature extraction records with exact decimal arithmetic, portable relative-path and line-range provenance, native JSON numbers with verbatim strings, strict missing-value semantics, cross-source conflict and context-bleed detection, and deterministic auditing. Use when reading papers, normalizing literature-derived tables, or verifying evidence-backed extraction outputs.
---

# 文献抽取标准化与证据核验

## 1. 输入盘点与段落级溯源边界

1. 先完整读取 `/input/case.json`、`task.md`、`output_contract` 及原始文献材料（正文/PDF/XML/JSON/表格），**严禁**按文件名或摘要猜测正文，也不要补造缺失数据。
2. **可移植相对路径与精确行号/元素定位**：`sources[]` 使用相对路径（如 `sources/paper.txt`，禁止裸文件名或宿主机绝对路径）；每条 `claims[]`/`normalized[]` 必须通过 `source_id` 直接关联 `sources[].id`，并给出精确行号范围（如 `L4-L5`）或结构化元素定位（`page`/`paragraph`/`table`/`row`/`xpath`/`json_path`）。
3. **段落级归因与防上下文串味（No Context Bleed）**：逐条核实所引段落/表格行确实支撑声明的队列、分母与数值；**严禁**把正文叙述中的限定词（如 `enrolled participants`）搬运到未出现该限定词的独立表格行或其他来源；区分正文与附表/登记表的不同分母；更正公告（erratum）仅作用于明确指定的论文与单元格，历史原值标记 `superseded` 并以 `superseded_by` 链接留档，不进入现行分析表。

## 2. 精确清洗与原生数值表示（`normalize.py`）

运行 `python3 normalize.py input.json cleaned.json [--rules rules.json]`（Python 3.9+ 标准库，无第三方依赖）：

- **输入与扩展规则**：UTF-8 JSON（顶层 `case_id`、`rows`，每行含 `id`/`measure`/`value`/`unit`/`locale`/`source`/`location`/`context`）；`--rules` 支持 `aliases`、`metrics`（十进制线性系数与可选 `min`/`max`）及按来源限定的 `missing_markers`。
- **原生 JSON 数值 + 逐字原文并存**：`normalize.py` 通过 `NumberToken` 与十进制精确乘法避免浮点漂移；写入最终 `result.json` 时，有效数值的 `value` 必须使用**原生 JSON 数字**（`int`/`float`，如 `0.667`），同时在 `raw_value`（或 `changes[].raw.value`）原样保留原文字符串（如 `"66.7%"`、`"-0.00000e+17"`）以兼顾下游统计与小数位保真。真实数值零（`0`/`0.0`）按有效数字保留，绝不视作缺失。
- **保守归并与行守恒**：完整身份（`source`/`location`/`context`/`denominator`/`measure`/`unit`）与数值均相同才标 `duplicates`；同身份不同值全部保留并记入 `conflicts`；校验 `input_count == len(normalized) + len(duplicates) + len(issues)`。

## 3. 严格缺失语义与来源限定图例

- **禁止折叠缺失语义**：不得把不同缺失含义笼统归为单一 `declared_missing`；每条缺失项必须写明细分 `missing_status`：`not_detected`、`not_reported`、`not_applicable`、`below_loq`、`below_lod`、`unreadable_or_missing_source` 或 `pending_clarification`。
- **按来源/表限定图例**：同一记号（如 `ND`）在不同论文或表格中可代表不同含义，禁止全局套用；无原文图例支撑的记号必须标为 `pending_clarification`。
- **禁止插补**：缺失项的数值字段保持 `null`（绝不将 ND/BLQ 替换为 `0` 或半检出限）；若原文给出明确 LOD/LOQ，须以 `limit_value`/`limit_unit`/`limit_source` 独立记录并附脚注定位。

## 4. 确定性证据与结果核验（`scripts/reading_audit.py`）

写入 `/app/output/result.json` 时，关键记录遵循最小溯源骨架：
- `sources[]`：`{id, file: "sources/...", status, location, lines, quote}`
- `claims[]` / `normalized[]`：`{id, source_id, measure, value: <number>, raw_value: "<verbatim>", unit, location, lines, context, denominator?, quote}`
- 缺失项（`issues[]` / `uncertainties[]`）：`{id, source_id, reason, missing_status, raw_value, value: null, limit_value?, limit_source?, declaration}`

将最终 `result.json`（含 `case_id`、`status`、`sources`、`uncertainties` 及 `output_contract` 全部字段）写入 `/app/output` 前，依次执行三项校验（任一返回非 0 须修复后再交付）：

```bash
# 1) 校验相对路径、source_id 关联、行号范围逐字引文与数值归因、原生数字类型及跨源上下文串味告警
python3 scripts/reading_audit.py verify-citations --result /app/output/result.json --sources-dir /input/sources

# 2) 检测跨来源/跨表数值矛盾与更正链接，确保未解冲突显式写入 uncertainties（禁止静默裁决）
python3 scripts/reading_audit.py check-conflicts --claims /app/output/result.json

# 3) 校验结构契约、缺失语义细分（禁止折叠/插补）、行守恒及诚实 partial/insufficient_evidence 状态
python3 scripts/reading_audit.py verify-result --result /app/output/result.json
```

## 5. 诚实状态与异常处理

- `status` 仅取 `complete`、`partial`、`insufficient_evidence`、`failed`。
- 存在缺失/不可读材料、未映射字段、未知单位、缺失语义待确认或未解冲突时，`status` **必须**为 `partial` 或 `insufficient_evidence`，并在 `uncertainties` 中逐项写明原因、涉及行号与人工复核位置。
- 详细说明、示例与自查标准见 [README.md](README.md)、[references/scorecard.md](references/scorecard.md) 与 [example/](example/README.md)。
