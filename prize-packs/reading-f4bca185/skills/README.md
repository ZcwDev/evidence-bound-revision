# 科研文献深度阅读、数据标准化与证据核验 Skill (`r8`)

本 Skill 面向“科研文献深度阅读与文献抽取数据清洗标准化”任务，提供**多层次科学综合框架**与两套纯 Python 3.9+ 标准库工具（无第三方依赖、无网络依赖）：

1. **`normalize.py`**：保留行级来源与原始数字记法（`NumberToken`）的精确十进制清洗、单位换算、保守去重/冲突分离与异常隔离工具。
2. **`scripts/reading_audit.py`**：轻量、契约友好的确定性阅读核验 CLI，兼容 `normalize.py` 与任意原生 `output_contract`（不强加私有 schema），拦截真实阅读错误：
   - **`verify-citations`**：校验源文件存在性、定位完整性（兼容页码/章节/段落/图表/行号/`xpath`/`json_path`）、逐字引文、数值溯源、**单位与量纲漂移**（如 `%` 与 `fraction` 百倍错位、同类物理单位未换算漂移），并对**因果过度外推**与**跨源上下文串味**给出告警。
   - **`check-conflicts`**：按 `(subject, measure, context, denominator, unit)` 区分不同统计分母与实验条件，检测跨文献/跨表冲突、静默裁决、无依据更正（`superseded`），并对**缺失基线对比**给出告警。
   - **`verify-result`**：校验 `case_id`/`status`/`sources`/`uncertainties`、行守恒、**禁止缺值数值插补**（如将 ND/BLQ 填为 `0`）、LOD/LOQ 限值出处与诚实状态降级。

## 证据契约（r8）

- **引文**：`quote` 只放连续逐字子串；表格/JSON 引单行，跨行用 `quote_lines` + `json_path` 并标 `quote_is_contiguous: false`。
- **单位**：源文件无单位词时，`unit_inferred: true` + `unit_basis`，或把单位移入 `context` 并删除 `unit`；缺失来源不赋单位。
- **缺失附件**：`file`/`path` 为 `null`，用 `label`、`declared_in`、`missing_status` 记录，不伪装成可解析路径。
- **去重**：原始数值只存 claims；conflicts 存派生差值，uncertainties/synthesis 用 id 引用。

## 目录结构

```text
.
├── SKILL.md                          # Agent 调用主指令（多层次阅读框架 + 工具契约）
├── README.md                         # 完整方法说明、规则库模板与脏数据治理手册
├── normalize.py                      # 精确十进制标准化 CLI（Python 3.9+ 标准库）
├── scripts/
│   └── reading_audit.py              # 契约友好阅读与证据核验 CLI
├── references/
│   └── scorecard.md                  # 面向五维评分表的交付前自查清单
└── example/
    ├── README.md                     # 最小接口示例说明（非正式案例）
    ├── sample_input.json             # 示意抽取输入
    ├── sample_rules.json             # 可复用规则库示例（别名/换算/缺值记号）
    ├── sample_result.json            # 示意输出
    └── sources/
        └── jmir_3369_excerpt.txt     # 示意原文节选
```

## 运行环境与调用流程

- **环境**：Python 3.9+ 标准库，无需 `pip install`。
- **步骤 1（精确标准化）**：
  ```bash
  python3 normalize.py input.json /app/work/cleaned.json --rules rules.json
  ```
- **步骤 2（按任务原生 `output_contract` 组装 `result.json` 并运行三项核验）**：
  ```bash
  python3 scripts/reading_audit.py verify-citations --result /app/output/result.json --sources-dir /input/sources
  python3 scripts/reading_audit.py check-conflicts --claims /app/output/result.json
  python3 scripts/reading_audit.py verify-result --result /app/output/result.json
  ```

## 可复用规则库与常见脏数据治理模式

| 脏数据类型 | 典型表现 | 处置边界（规则可改 vs 人工复核） |
|---|---|---|
| 同义字段/指标名 | `F1 score` / `F1`、`Sensitivity` / `Recall` | 通过 `rules.json` 的 `aliases` 显式映射；未映射指标入 `issues` |
| 单位与数量级漂移 | `66.7%` 错写为 `0.667%` 或 `66.7 fraction`、`mg/dL` vs `mmol/L` | 线性换算由 `metrics.convert` 精确十进制执行并记入 `changes`；非线性/未知单位入 `issues`；`reading_audit.py` 拦截量纲漂移 |
| 数字区域与千分位 | `66,7`（`comma`）与 `1,234.5`（`dot` + `group_mark`） | 必须显式声明 `locale` 与可选 `group_mark`；歧义写法入 `issues` |
| 缺失值与检出限 | `NR`、`ND`、`<LOQ`、`N/A`、`-` | 禁止插补 `0` 或半检出限；按来源区分 `not_detected`/`below_lod`/`below_loq`/`not_reported`/`not_applicable`/`pending_clarification` 并保留限值出处 |
| 重复记录 vs 实验冲突 | 同源同条件同值 vs 同条件异值 vs 不同分母/队列 | 完全同身份同值归 `duplicates`；不同分母/条件分开保留；同身份异值保留并写入 `conflicts` + `uncertainties` |
| 观察性因果外推与缺基线 | 观察性相关写成“证明因果”；声称“优于”却无基线数值 | `reading_audit.py` 输出告警提示，确保表述忠实于研究设计与对照实验 |

## 边界与维护说明

- `normalize.py` 专注精确十进制线性换算与保守归并；温标偏移、分子量依赖换算等非线性公式须在外部显式写明公式与原文出处。
- `example/` 仅用于验证接口与命令可执行性，不冒充任何正式评测案例或预制答案。

## 多领域标准化规则（2026-12-09，真实场景补充）

`references/rules_multidomain.json` 是 `normalize.py --rules` 的扩展规则：在原有 4 个 ML 指标之外，覆盖化学/流行病学/临床常见度量（yield、conversion、ee、purity、prevalence、incidence、coverage、efficacy、ratio、count、temperature、time、mass、amount、concentration、volume、length 等）。设计原则：

- 只做**单位拼写归一**（percent→%、℃→°C、µM→mM×0.001）与**精确十进制线性换算**；需要偏移量（K↔°C）或分子量（mg/mL↔mM）的换算故意不收，让它们以 `unsupported_unit` 浮出来而不是被猜。
- ML 指标族仍按原约定归一到 fraction；其他百分比度量保持 % 为标准单位（化学/流行病学惯例），不强行换成 fraction。
- `normalize.py` 新增**仅在没有精确别名时**才触发的词元匹配（`auroc_hiv`→auroc、`..._art_coverage`→coverage），精确匹配路径与原来逐字节一致（随包 sample 输出已验证不变）。

真实材料验证：HIV-ML 论文 14 条记录从 0 条标准化到 11 条（3 条无值/句式值诚实进 issues）；化学论文 30 条从 0 到 27（dr 以 "95:5" 文本给出，诚实拒绝）。
