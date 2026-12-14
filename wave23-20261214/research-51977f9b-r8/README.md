# Reproducible Systematic Review Skill (r4)

可复核系统性文献综述（`reproducible-systematic-review`）Skill 的 r4 交付说明。本包面向在固定科研语料或明确检索范围内执行系统性文献综述的 Agent 与研究者，将“来源冻结 → 两轮筛查与 PRISMA 计数对账 → 证据提取与质量评价 → 有界综合与论断回链校验”固化为可独立复核、零外部依赖的执行链路。

## 目录结构

```text
submission/
├── SKILL.md                  # Agent 加载的 Skill 本体与操作规范（r4）
├── reconcile.py              # 零依赖 Python 3.9+ 校验脚本（intake / screen / claims）
├── README.md                 # 本使用与方法说明
├── references/
│   └── scorecard.md          # 评测维度对齐与交付自查清单
└── example/                  # 最小可运行示例（明确标注为示意，非正式测试案例）
    ├── README.md
    ├── corpus/               # 4 份示意文本文献（含同一研究的两份报道）
    ├── screening.json        # 示意两轮筛查记录
    └── claims.json           # 示意综合论断与证据定位表
```

## 环境与依赖

- **运行时**：Python 3.9+，仅使用标准库（`argparse`, `collections`, `hashlib`, `json`, `os`, `pathlib`, `sys`, `tempfile`），无需 `pip install` 或外网访问。
- **安装路径（Harbor 运行时约定）**：评估器将本目录安装到 `/skills/weekly-skill/`，正式案例输入位于 `/input/`，工作文件位于 `/app/work/`，最终交付物位于 `/app/output/`。

## 核心方法与三步验证闭环

r4 在完整保留 r3 的 PRISMA 计数守恒校验、DOI 去重校验与 SHA-256 来源绑定机制基础上，新增两个子命令：

1. **`intake`（一步冻结语料登记）**：自动遍历 `--source-root` 下所有常规文件（忽略隐藏文件与符号链接），按确定性路径顺序分配记录 ID、计算文件 SHA-256、原子写出冻结清单 `intake.json`，并在 stdout 返回 `registry_sha256`。消除手工编写登记表与逐文件计算哈希的开销与抄写错误。
2. **`reconcile`（兼容 r3 默认位置参数或 `screen` 子命令）**：校验两轮筛查流（`identified` → `duplicates` / `title_screened` → `title_excluded` / `fulltext_sought` → `fulltext_unavailable` / `fulltext_assessed` → `fulltext_excluded` / `fulltext_unclear` / `included_reports` / `included_studies`），核对 `intake.json` 整体摘要与每份被评估全文的字节哈希绑定，防止筛查后静默替换原文。
3. **`claims`（论断回链与防重复计数校验）**：验证每条综合论断：
   - 至少映射 1 个已纳入的 `study_id` 且每条证据具有非空 `source_locator`；
   - 严禁引用 `excluded`、`unavailable`、`unclear`、`duplicate` 或未知记录；
   - 校验 `record_id` 与 `study_id` 映射同筛查表一致；
   - 检测同一论断中引用同一 `study_id` 下多篇报道造成的研究级重复计数（除非显式标记 `allow_multi_report_same_study: true` 且 `reported_study_count` 不超过实际独立 `study_id` 数量）。

## 调用步骤

```bash
# Step 1: 筛查前冻结语料清单（获取 registry_sha256）
python3 reconcile.py intake \
  --source-root ./example/corpus \
  --out /tmp/r4-demo-intake.json \
  --version 2026-12

# Step 2: 筛查后对账 PRISMA 计数与来源哈希（将上一步输出中的 registry_sha256 填入）
python3 reconcile.py ./example/screening.json /tmp/r4-demo-counts.json \
  --source-root ./example/corpus \
  --registry /tmp/r4-demo-intake.json \
  --registry-sha256 "<上一步输出的 registry_sha256>"

# Step 3: 综合后验证论断回链与研究级防重复计数
python3 reconcile.py claims \
  --screening ./example/screening.json \
  --claims ./example/claims.json \
  --out /tmp/r4-demo-claims-audit.json
```

## 适用范围与局限

- **适用**：固定语料包或明确数据库检索范围下的系统性文献综述、证据筛选、冲突证据矩阵整理与可复核综合。
- **局限**：
  - `reconcile.py` 验证结构一致性、状态流守恒、文件字节绑定与论断—研究映射，不替代研究者对全文语义、统计量纲与偏倚风险的实质阅读核验。
  - 当输入为固定语料包时，综合结论严格限定在该语料范围内，不做全球文献全面性或已完成新实验的声明。
  - 冻结清单与摘要仅绑定当前运行读到的本地文件，外部文献真实性仍需结合原始题录与出版源核对。

## 异常处理与预算保护

- **输出防覆盖**：脚本使用同文件系统临时目录 + `os.link` 原子落盘，拒绝覆盖已有输出文件或写入 `--source-root` 内部。修复输入重跑时请使用新文件名（如 `screening-counts-v2.json`）。
- **空语料 / 全文不可得**：当语料目录无常规文件时，`intake` 生成 `{}` 冻结清单；筛查表中全文不可得项标注 `fulltext_state: "unavailable"` 并给出 `reason`，保留在流程计数与局限说明中。
- **预算安全原则**：在受限模型调用预算下，每个验证子命令最多执行 2 次（首次 + 最多 1 次修复重跑）；若仍存在未解决错误，据实记录错误原文到 `uncertainty` 与运行状态，确保诚实部分结果按期交付。
