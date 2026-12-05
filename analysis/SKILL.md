---
name: traceable-data-analysis
description: Execute a reproducible scientific data workflow from actual tables or SQLite through cleaning, statistics, visualization, cross-source parity verification, and evidence-linked reporting.
---

# 科研数据分析（R5）

适用 CSV、TSV、Excel、SQLite 和可用脚本解析的科研数据。以运行时 `/input/case.json`、任务说明、数据字典和文件字节为准。读取实际数据，切勿用数据集名字或示例数字推断字段、样本和答案。

1. **明确交付口径。** 读 `case_id`、`output_contract`、实际任务与资源目录。建立任务要求到源文件、分析口径和产物的对应表。预先明确统计单位和观测单位、筛选条件、指标单位、主对比和分母，识别 SQL、图表和复现脚本是否必需。在 `/app/work` 执行，写到 `/app/output`，尽早保存带真实状态的 `result.json`。不要覆盖原数据。
2. **剖析原始输入与跨源对账。** 优先读取字典并采样，检查字段别名、编码、表粒度、键、单位、缺失符号和行数。多列 CSV/TSV 或题给 SQLite 存在时，优先使用 `scripts/parity_audit.py` 做快速画像、安全编码检测或 CSV-vs-SQLite 一致性核对；Excel 按实际 sheet 读入并保存来源行列。SQLite 用 SQL 语法明确连接、字段和空值，检查 join 基数及连接前后行数；CSV 和 SQLite 即使来自同名数据也须逐个核对，切勿把从 CSV 临时构造的数据库当作题给 SQLite。
3. **按字典清洗。** 先固定规则后执行。精确重复、重复键和真实重复测量分开；键冲突列待复核。保留源值、行键、规则、前后行数与原因。对非法数和缺失值分别计数，对极端值保留并标记，除非有题给排除或更正依据。缺失和无效值按任务与分析所需字段确定分母，报告分组缺失，切勿默认全表 complete case、补零或 winsorize。
4. **实际计算。** 用工作脚本记录加载、清洗、统计、绘图和逐步核对。分组汇总先给总 n、有效 n、缺失 n、均值和样本 SD（当组内有效样本 `n < 2` 时，样本 SD 显式记为 `null`/`NA`，禁止因单样本分组报错中断）。回归报告样本、公式、效应单位、区间、拟合与残差诊断；分类题依据目标设计验证、防泄漏、记录拆分和随机种子；有配对、群组或重复测量时沿真实单位处理相关。使用假设检验时交代设计、适用前提、效果量与区间、多重比较和敏感性，拒绝把观察差异解释为因果。题意只要求描述时只给描述。按实际问题选原始散点、分组分布、残差或趋势图，附单位、分母、缺失和图注。
5. **相互对账与稳健交付。** 从同一已验证分析表生成数字、图与报告；必要时针对题给数据库独立查询，保存 SQL、行列、过滤规则和结果。独立复核至少一个关键数值，核对分组总行数、空值分母、文件能打开与可复跑。分别记录输入不存在、计算失败、证据不足三类状态；只将真实成功项标为完成。原样匹配 `output_contract` 所有字段和 `case_id`。输出路径实际存在后再写进 `result.json`。

## 多列画像、SQLite 安全检查与跨源对账（`scripts/parity_audit.py`）

已安装时用 `python3 /skills/weekly-skill/scripts/parity_audit.py ...`（仅依赖 Python 3.9+ 标准库，零外部依赖）。

**预算与容错守则（Budget-Safe）：**
- 每个案例最多调用 `parity_audit.py` **2 次**（例如：1 次 `profile-csv` 或 `sqlite-safe-inspect`，必要时加 1 次 `reconcile`），避免反复扫描消耗模型步数或运行时间。
- 审计脚本用于**辅助发现问题并产出可核验 JSON 证据**，**绝不阻塞主分析交付**：若脚本返回非零（如 `reconcile` 发现差异退出 1，或遇特殊方言退出 2），立即记录其 JSON/stderr 到异常说明中，继续完成并交付诚实标记状态的分析结果与 `result.json`。

常用子命令：
- **多列一次性画像（含单样本组安全 SD）**：
  ```sh
  python3 /skills/weekly-skill/scripts/parity_audit.py profile-csv data.csv \
    --group arm -o /app/work/csv_profile.json
  ```
  一次性统计全部数值列与分类列的精确行数、缺失数、均值、中位数、样本 SD（`n < 2` 时优雅输出 `null`，不会崩溃）与分母对账。
- **SQLite 编码安全只读检查**：
  ```sh
  python3 /skills/weekly-skill/scripts/parity_audit.py sqlite-safe-inspect measurements.sqlite \
    -o /app/work/sqlite_inspect.json
  ```
  使用 `typeof(col)` 与 `CASE WHEN typeof(col) IN ('text','blob') THEN CAST(col AS BLOB) ELSE col END` 绕过 `sqlite3` 默认 UTF-8 解码崩溃，将非法非 UTF-8 的 `TEXT` 字节与原始 `BLOB` 单元格无损记录到 `encoding_anomalies`（含 `row_id`、`column`、`storage_type`、`raw_hex`）。
- **CSV 与 SQLite 跨源一致性对账**：
  ```sh
  python3 /skills/weekly-skill/scripts/parity_audit.py reconcile data.csv measurements.sqlite \
    --table measurements --rel-tol 1e-6 -o /app/work/parity_report.json
  ```
  核对行数、字段名与顺序、SQLite 编码洁净度及所有数值列的 `n_valid`、均值与总和（在容差内）。一致退出 `0`（`parity_passed`），存在差异退出 `1`（`parity_mismatch` 并写出完整差异明细），I/O 或参数错误退出 `2`。

## 单列描述与只读 SQL 审计（`table_audit.py`）

已安装时用 `python3 /skills/weekly-skill/table_audit.py ...`。脚本需要 Python 3.9+ 标准库；PNG/SVG 需要 Matplotlib 3.6+，只有运行环境可用时才调用。工具为显式字典口径的 CSV/TSV 单数值列和可选分组的描述工作流，以及独立的 SQLite 只读查询；扩展统计或复杂输入用运行时科学 Python 写脚本，按上述检查点验收。

最小示例（示意输入，非正式案例）：`tiny.csv` 为 `arm,mass_g` 表头、`A,7`、`A,9` 和 `A,NA` 三行。运行 `python3 table_audit.py profile tiny.csv /app/output/profile --value mass_g --group arm --missing NA --unit g --plot`，应得 A 总行数 3、有效 2、均值 8 g、样本 SD 1.4142 g，随附原文件快照、带来源行号的清洗 CSV、事件 JSONL、汇总 JSON、Markdown 报告和散点图。使用新目录；成功完成才一次性写出，失败可用新目录重试或查看终端错误。

SQLite 示例：`python3 table_audit.py sql measurements.sqlite results.sql /app/output/query.json`。只读打开，记录源文件 SHA-256、原 SQL、SQLite 版本、列和记录。每次一条查询。对含活跃 WAL 的库谨慎核查一致性；工具会记录已发现的 WAL 哈希，禁止用正在变动的快照作稳定来源。

若 SQLite 返回 `BLOB` 或包含非法非 UTF-8 的 `TEXT` 字节，优先用 `scripts/parity_audit.py sqlite-safe-inspect` 定位全部异常单元，再在业务查询中按 `typeof(column)` 分流并用 `CASE WHEN col IS NULL THEN NULL ELSE hex(CAST(col AS BLOB)) END AS col_hex` 做可逆编码，保留原查询和改写查询。必需的异常单元未处理时，顶层按实际标记未完成或部分完成。

## 合并前的键与行数核对（`join_audit.py`）

先从数据字典确定两侧表各行的科学单位、真实业务键、键的组成和许可关系。对两张 UTF-8 CSV 可用标准库执行：

```sh
python3 /skills/weekly-skill/join_audit.py observations.csv reference.csv join-check.json \
  --key sample_id reference_id --relationship many-to-one
```

每个 `--key` 给出一对列名，复合键按顺序重复。原字符串精确比较，保留前导零和空格。空字符串及明确给定的 `--missing` 标记为缺键，不参与匹配。工具分别记录缺键、非缺键但无匹配、重复键、源行起始位置和预期内连接/左连接行数。只有任务要求每条左记录匹配时，才加 `--require-full-left-match`。退出 `0` 表示通过，`1` 表示违反并生成审计，`2` 表示输入或写出失败。审计本身只计算行数，没有合并；核对单位、按题意执行实际合并，并复查实际行数、分析单位和报告分母。

## 附带参考与最小示例

- 完整用法与边界说明见 [README.md](README.md)
- 交付前自检评分表见 [references/scorecard.md](references/scorecard.md)
- 自包含最小 CSV + SQLite 示意案例（明确标为示例）见 [example/README.md](example/README.md)
