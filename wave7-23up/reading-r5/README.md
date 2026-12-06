# Sourced Measurement Normalization & Reading Audit Skill (`r5`)

本 Skill 面向“科研文献阅读与文献抽取数据清洗标准化”任务，提供两套纯 Python 3 标准库工具：

1. **`normalize.py`**：保留行级来源与原始数字记法（`NumberToken`）的精确十进制清洗、单位换算、去重/冲突分离与异常分流工具。
2. **`scripts/reading_audit.py`**：交付前确定性证据核验工具，覆盖：
   - **`verify-citations`**：可移植相对路径、`source_id -> sources[].id` 关联、精确行号范围/元素定位与行区间内逐字引文/数值归因、原生 JSON 数值 + 原文字符串并存检查，以及跨来源/跨段落上下文串味（context bleed）告警。
   - **`check-conflicts`**：按 `(subject, measure, context, denominator, unit)` 区分不同统计分母，检测跨来源/跨表数值矛盾、静默裁决及无依据更正（`superseded`），确保未解冲突显式写入 `uncertainties`。
   - **`verify-result`**：校验 `case_id`/`status`/`sources`/`uncertainties` 契约、严格缺失语义细分（禁止折叠为单一 `declared_missing` 或插补数值）、LOD/LOQ 限值出处、行守恒及诚实降级状态。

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

- **Python 版本**：Python 3.9+（仅使用标准库，无第三方依赖）。

## 完整调用流程

### 步骤 1：清洗与单位标准化

```bash
python3 normalize.py input.json /app/work/cleaned.json --rules rules.json
```

### 步骤 2：整合输出并运行三项确定性核验

将清洗结果与阅读结论整合为符合 `output_contract` 的 `result.json`（使用相对路径、`source_id` 关联、原生 JSON 数字 + `raw_value`、精确 `Lstart-Lend` 行号及细分 `missing_status`），然后执行：

```bash
python3 scripts/reading_audit.py verify-citations --result /app/output/result.json --sources-dir /input/sources
python3 scripts/reading_audit.py check-conflicts --claims /app/output/result.json
python3 scripts/reading_audit.py verify-result --result /app/output/result.json
```

- 返回码 `0`：校验通过（可能附带 `warning`，例如 `context_bleed_warning`，供人工复核）。
- 返回码 `1`：存在审计违规（JSON 输出 `findings` 列出每条违规代码与定位）。
- 返回码 `2`：输入文件缺失或 JSON 语法错误。

## 失败处理与人工接管

- 若输入材料缺失、加密或无法解析：在 `sources` 中标记 `"status": "unreadable"` 或 `"missing"`，将 `status` 设为 `partial` 或 `insufficient_evidence`，并在 `uncertainties` 写明受影响字段与人工复核建议。
- 若多篇文献或同一文献不同位置给出矛盾数值：禁止静默覆盖或取平均，必须在 `conflicts` 与 `uncertainties` 中同时保留原值、出处与定位。
- 若出现缺失记号（如 `NR`/`ND`/`<LOQ`）：按来源图例显式归类为 `not_reported`/`not_detected`/`below_loq`/`not_applicable`/`pending_clarification`，保持 `value: null`，不得静默插补。
