# analysis-a0e888fa v2｜科研数据清洗与处理：模型判断，程序执行并证明

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/analysis-a0e888fa-v2（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

> 12 月赛 `challenge-a0e888fa`。本包是 v1（平台分 72.67）按评测方公开的 6 条批评重做后的版本。零提交；未调用模型；全部离线可跑。

## 与 v1 的根本区别

v1 让 Agent 自己写清洗代码，脚本只在事后审计。评测方对 v1（周赛四期 `rule-driven-table-cleaning`）的结论是一句话：**「规则写在表里，但没写进结果里；自检只查流程完整性，不查结果正确性。」**

v2 把职责拆开：Agent 只读字典和工单、写下几条判断（日期顺序、重复键、异常策略），**不再写清洗代码、不再碰单元格**；`clean_table.py` 一遍跑完全部步骤并交齐六份产物；`selfcheck` 用八条独立重算证明「改得对」，而不是「跑完了」。

## 评测方 6 条批评 → v2 的回应 → 可复现的验收

| # | 评测方批评（v1） | v2 做法 | 验收（`tests/test_clean_table.py`） |
|---|---|---|---|
| 1 | 换算后表头单位没改 | 表头重写为目标单位，另加 `unit_after` 列 | `test_R1_header_unit_follows_conversion` |
| 2 | `>100`、`ND`、`<0.05` 压成一种 | 六类语义分开；删失值保留关系符与界限原文 | `test_R2_censored_semantics_not_collapsed` |
| 3 | 换单位后异常检查被 `continue` 跳过 | 流水线每步必执行；QC 在目标单位上跑；标志叠加不覆盖（`numeric\|qc_violation\|outlier_suspect`） | `test_R3_qc_runs_after_conversion` |
| 4 | `3/11/2024` 认不出还报成功 | 认 M/D/YYYY、D.M.YYYY（按声明的顺序）；认不出写 `UNPARSED_DATE:` 并计数 | `test_R4_mdy_date_parsed_and_unparsed_flagged` |
| 5 | 小样本硬套 IQR | n < min_n 时用物理上下限 + 备注关键词，方法名如实写明 | `test_R5_small_sample_outlier_method_declared` |
| 6 | **自检只查流程完整性** | 八条检查全部独立重算：守恒、表头单位、换算算术、日期、删失语义、QC 从数值重数、报告数与表重数、交付洁净 | `test_R6_selfcheck_catches_each_injected_defect`：注入 6 种缺陷，6 个不同错误码全部命中 |

另附不变量测试：行数守恒、近似重复合并 / 冲突重复隔离、报告数字由表重数、两次运行逐字节相同、GB18030 编码、源文件未动、日志可逆、交付无路径、空表、缺文件。

## 包内结构

```text
skills/scientific-data-cleaning-v2/
  SKILL.md                 Agent 指令：读→判断→执行→自检→交付；单行 description
  scripts/clean_table.py   clean / selfcheck / inject 三个子命令，Python 3.9+ 标准库
  tests/test_clean_table.py 16 项 unittest（6 条评审批评 + 10 项不变量/鲁棒性）
  example/case-01/         公开样例：字典、工单、GB18030 原表、faults.json（每一处注入故障都登记）
  demo/run_demo.sh         0.9 秒跑完：清洗→自检通过→六种注入→自检逐个拦截→两次运行逐字节相同
run-record.json            命令、耗时、输入输出哈希、源码哈希、未做事项
SUBMISSION.md              官方路演模板：好任务 / 好作品 / 好效果 / 亮点 / 遗憾
ROADSHOW.md                3 分钟口播稿与问答备料
```

## 复跑

```bash
cd prize-packs/analysis-a0e888fa-v2/skills/scientific-data-cleaning-v2
sh demo/run_demo.sh
python3 -m unittest discover -s tests -p 'test_*.py'
```

## 已验证

- 样例 17 行原始记录（含 1 条空行、1 条字段数不齐、1 条近似重复、1 条冲突重复、6 类缺失/删失语义、3 种日期写法、1 个超物理上限值、GB18030 中文备注）：14 行保留、1 行合并、2 行隔离，守恒成立。
- 清洗 45 ms，自检 44 ms，16 项测试 1.6 s；两次运行 `cleaned.csv`、`quality_report.json`、`change_log.jsonl` 逐字节相同。
- 六种注入缺陷全部被自检拦截，错误码互不相同。

## 边界（如实）

- 样例是公开注入样例，不是正式案例；正式三案由平台隐藏运行。评测方若用真实表加试，v2 的规则文件机制可以直接承接。
- **未做基础 Agent 对照**：本地不调用模型；平台在正式案例上生成对照。
- 不支持 Excel 输入与跨表关联；不填补缺失（按题面要求）。
- 没有提交；12 月赛本题剩 3 次，是否用此版本提交由用户决定。

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Clean a raw scientific table end-to-end from its data dictionary and cleaning workorder (missing-value taxonomy, censored values, unit conversion with header rewrite, date normalization, key-normalized duplicate resoluti

**怎么运行**（无模型、无网络）：
```sh
cd skills/scientific-data-cleaning-v2 && sh demo/run_demo.sh
```
本机结果：一键通过——清洗 45 ms、自检八条全过、六种注入缺陷被逐个拦截、两次运行逐字节相同。

**示例与失败路径**：`demo/run_demo.sh` 第 3 段注入六种缺陷（表头不换、删失压扁、QC 跳过、日期不标、报告数加一、删行不记账），自检逐个报出不同错误码。

**真实使用情况（如实）**：SciX 真实 Agent 实跑（run 8929fa1d，scix/dspro-high，379 s，27 次工具调用）：Agent 自行识别 GB18030、写出带依据的 rules.json、运行清洗与自检、交付契约完整的 6 份产物；我方独立重跑 selfcheck 8/8 通过。实跑暴露一处缺陷（case_id 取自目录名而非 case.json）已修复。证据：`actual-use/scix-run-8929fa1d.json`。

**边界**：不支持 Excel 与跨表关联；不填补缺失（题面禁止）。

**运行记录**：`run-record.json`；技能文件在本次实用性升级中未改动。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
