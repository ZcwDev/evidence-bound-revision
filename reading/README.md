# Sourced Measurement Normalization & Reading Audit Skill (`r4`)

本 Skill 面向“科研文献阅读与文献抽取数据清洗标准化”任务，提供两套纯 Python 3 标准库工具：

1. **`normalize.py`**：保留行级来源与原始数字记法（`NumberToken`）的精确十进制清洗、单位换算、去重/冲突分离与异常分流工具。
2. **`scripts/reading_audit.py`**：交付前确定性证据核验工具，覆盖引用与逐字引文校验（`verify-citations`）、跨来源矛盾与未公开冲突检查（`check-conflicts`）以及结果契约与诚实状态校验（`verify-result`）。

## 目录结构

```text
.
├── SKILL.md                    # Agent 调用主指令（含 YAML frontmatter）
├── README.md                   # 使用说明、方法边界与自查指南
├── normalize.py                # 精确十进制标准化与行级变更追踪脚本
├── scripts/
│   └── reading_audit.py        # 引用核验 / 冲突检查 / 结果契约校验 CLI
├── references/
│   └── scorecard.md            # 五维自查与交付核验清单
└── example/                    # 最小可运行示例（仅作接口演示，非正式评测用例）
    ├── README.md
    ├── sources/jmir_3369_excerpt.txt
    ├── sample_input.json
    ├── sample_rules.json
    └── sample_result.json
```

## 运行环境与依赖

- **Python 版本**：Python 3.9+（仅使用标准库：`argparse`, `collections`, `decimal`, `json`, `pathlib`, `re`, `sys`, `xml.etree.ElementTree`）。
- **外部依赖**：无，无需 `pip install`。

## 完整调用流程

### 步骤 1：清洗与单位标准化

```bash
python3 normalize.py input.json /app/work/cleaned.json --rules rules.json
```

关键特性：
- **精确十进制**：使用 `decimal.Decimal` 与动态精度上下文，不引入二进制浮点误差。
- **原始记法保真**：通过 `NumberToken` 保留 JSON 数字的原始指数、末尾零与类型；字符串数字按显式 `locale`（`dot`/`comma`）和可选 `group_mark` 解析。
- **保守合并**：仅当 `(source, location, context, measure, unit)` 与换算后数值完全一致时才归入 `duplicates`；同身份不同值全部保留并进入 `conflicts`。
- **异常隔离**：`unmapped_measure`、`unsupported_unit`、`incomplete_provenance_or_context`、`declared_missing_value`、`missing_value`、`undeclared_number_locale`、`outside_declared_range` 全部进入 `issues`，不编造数据。

### 步骤 2：整合输出并运行证据核验

将清洗结果与阅读结论整合为符合 `output_contract` 的 `result.json`（至少包含 `case_id`、`status`、`sources`、`uncertainties`），然后执行三项核验：

```bash
python3 scripts/reading_audit.py verify-citations --result /app/output/result.json --sources-dir /input/sources
python3 scripts/reading_audit.py check-conflicts --claims /app/output/result.json
python3 scripts/reading_audit.py verify-result --result /app/output/result.json
```

- 返回码 `0`：校验通过。
- 返回码 `1`：存在审计违规（JSON 输出 `findings` 列出每条违规代码与定位）。
- 返回码 `2`：输入文件缺失或 JSON 语法错误。

## 适用场景与限制

- **适用**：文献指标抽取表清洗、跨论文指标汇总与冲突排查、带原文定位的科研问答/结构化抽取核验。
- **限制**：
  - `normalize.py` 当前内置线性比例换算；涉及零点偏移（如 °C ↔ K）或依赖分母重算的指标需在外部显式记录公式与原文证据。
  - `verify-citations` 直接检索文本/XML/HTML/JSON/JSONL 文件；若原材为二进制 PDF，需先用环境内置 PDF 抽取工具转为保留页码标记的文本文件后再校验。

## 失败处理与人工接管

- 若输入材料缺失、加密或无法解析：在 `sources` 中标记 `"status": "unreadable"` 或 `"missing"`，将 `status` 设为 `partial` 或 `insufficient_evidence`，并在 `uncertainties` 写明受影响字段与人工复核建议。
- 若多篇文献或同一文献不同位置给出矛盾数值：禁止静默覆盖或取平均，必须在 `conflicts` 与 `uncertainties` 中同时保留原值、出处与定位。
