# DRF-HO-01 开发运行归档（schema 归一化夹具）

这是一份自建开发夹具，用来复现 R3 讨论起草 Skill 的输入、输出和确定性审计。它不是官方案例，也不是平台 A/B 成绩。

## 为什么有归一化 sources

原始 `sources.json` 用 `findings[].citation = "Chen et al. (2023)"` 记录文献；R3 的 `verify-attribution` 只从 `studies[].author/year` 读取引文，因此原始输入会报 `unverified_or_fabricated_citation`。

`sources.normalized.json` 只补审计所需的结构字段：

- `studies`：Chen 2023，兔离体模型；
- `required_findings`：F1 爆破压/1 小时、F2 第 7 天角膜水肿/p=0.41；
- `temporal_bindings`：F1/F2 的实体-时间绑定；
- `allowed_numbers`、`record_text`、`not_reported_items`。

事实、数值、时间点和未报告项均来自原始 `sources.json`，没有新增研究结论，也没有改 `discussion.md`。

## 文件

| 文件 | 用途 |
| --- | --- |
| `case.json` | 原始开发案例任务 |
| `sources.json` | 原始来源记录 |
| `sources.normalized.json` | 只补审计结构字段的归一化版本 |
| `discussion.md` | R3 Skill 的讨论稿输出 |
| `audit-hedging.json` | 原始 sources 上的防御性表达审计，`passed=true` |
| `audit-attribution.normalized.json` | 归一化 sources 上的引文/数值/时间绑定审计，`passed=true`、0 violation |
| `audit-hedging.normalized.json` | 归一化 sources 上的 hedging 审计，`passed=true` |
| `run_record_archived_r3.json` | Skill 版本、输入/输出哈希、审计结果、限制 |

## 结果

- `check-hedging`：0 violation，保留 2 个限定（“提示”、阴性结果）。
- `verify-attribution`：`passed=true`，F1/F2 覆盖，F1/F2 时间绑定验证，0 violation。
- 讨论稿保留 142 ± 18 mmHg、固化结束后 1 小时、p=0.41、Chen 2023 的 118 mmHg、单中心/28 天随访边界，以及“未报告预先功效计算”与“未报告 6 个月内皮计数”的区别。

## 限制

- 原始 sources 与审计脚本 schema 不兼容；这个夹具证明“输入按脚本 schema 归一化后”审计可通过，不证明脚本能直接吃任意 `findings[].citation` 输入。
- `discussion.md` 是开发夹具输出，不是官方固定案例答案。
- 模型与随机设置未报告；官方固定案例和 A/B 由平台执行。
