---
name: sourced-measurement-normalization
description: Clean and standardize numeric measurements from scientific literature extraction records with exact decimal arithmetic, line-level provenance, cross-source conflict preservation, and deterministic citation/result auditing. Use when reading papers, normalizing literature-derived tables, or verifying evidence-backed extraction outputs.
---

# 文献抽取标准化与证据核验

## 1. 输入盘点与事实边界

1. 先读取 `/input/case.json`、`task.md`、`output_contract` 及原始文献材料（正文/PDF/XML/JSON/表格），**不要**根据标签猜测正文内容，也不要补造缺失数据。
2. 逐行保留原始字符串、来源文件/标识、原文定位（页码/章节/段落/表号）、研究条件（`context`：样本、实验、处理、剂量、时间、分母、统计量）、单位与独立行号 `id`。
3. 先确认题给的数字区域设置（`locale`: `dot`/`comma`，可选 `group_mark` 与小数点不同）、单位规则和显式缺失记号（`missing_markers`）。不同来源或不同定位默认各自保留；跨出处归并须另行人工裁决。

## 2. 精确清洗与标准化（`normalize.py`）

运行 `python3 normalize.py input.json cleaned.json [--rules rules.json]`（Python 3.9+ 标准库，无第三方依赖）：

- **输入格式**：UTF-8 JSON，顶层含 `case_id`、`rows`；每行含 `id`、`measure`、`value`、`unit`、`locale`、`source`、`location`、`context`（可选 `group_mark`）。
- **扩展规则**：`--rules` 支持 `aliases`（小写别名 -> 规范指标）、`metrics`（`unit`、`convert` 十进制线性系数、可选 `min`/`max`）及 `missing_markers`（记号 -> 原文含义与页码）。默认支持 `sensitivity`/`recall`/`precision`/`f1`（单位 `fraction`/`%`/`percent`）。
- **保真原则**：
  - JSON 数字按 `NumberToken` 原样读取，保留指数和末尾零；按十进制精确乘法换算，输出定点字符串，原值与系数留在 `changes`。
  - 默认不猜单位、额外符号、显著位数或别名；温标偏移等非线性换算须在外部显式记录公式与原文证据。
  - 完整研究身份（`source`/`location`/`context`/`measure`/`unit`）与数值均相同才标为 `duplicates`；身份相同但值不同全部保留并记入 `conflicts`；未映射、缺值、未知单位、上下文缺失、越界均记入 `issues`。
  - 核对行守恒：`input_count == len(normalized) + len(duplicates) + len(issues)`。

## 3. 确定性证据与结果核验（`scripts/reading_audit.py`）

在 `/app/work` 完成清洗并将最终 `result.json`（含 `case_id`、`status`、`sources`、`uncertainties` 及 `output_contract` 全部字段）写入 `/app/output` 前，依次执行三项确定性校验（任一返回非 0 退出码均须修复后再交付）：

```bash
# 1) 核验引用文件存在性、逐字引文匹配（文本/XML/JSON）、定位完整性和数值溯源
python3 scripts/reading_audit.py verify-citations --result /app/output/result.json --sources-dir /input/sources

# 2) 检测跨来源/跨表数值与结论矛盾，确保未解决冲突显式写入 uncertainties（禁止静默裁决）
python3 scripts/reading_audit.py check-conflicts --claims /app/output/result.json

# 3) 校验 case_id/status/sources/uncertainties 结构及行守恒；缺材/不可读/未解冲突必须标为 partial 或 insufficient_evidence
python3 scripts/reading_audit.py verify-result --result /app/output/result.json
```

## 4. 诚实状态与异常处理

- `status` 取值：`complete`、`partial`、`insufficient_evidence`、`failed`。
- 只要存在缺失/不可读材料、未映射字段、未知单位、声明缺失值或未解决冲突，`status` **必须**为 `partial` 或 `insufficient_evidence`，并在 `uncertainties` 中逐项写明原因、涉及行号与人工接管位置。
- 详细方法、示例与自查标准见 [README.md](README.md)、[references/scorecard.md](references/scorecard.md) 与 [example/](example/README.md)。
