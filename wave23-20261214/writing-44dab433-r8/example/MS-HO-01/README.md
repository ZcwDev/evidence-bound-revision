# MS-HO-01 开发运行归档（非正式案例）

本目录是自建开发案例的真实运行归档，用于说明 R2 写作协议在完整 IMRaD 任务上的输入、输出、哈希和状态。

- 数据为合成队列数据，不是真实患者数据，也不是官方固定案例。
- 根目录是第一次归档运行（R2 协议）；`run2/` 是 ZCode 的第二次独立生成，用于检查重复运行稳定性。
- 两次运行使用同一组输入，关键队列与效应数值一致；正文措辞不同，属于正常生成差异。
- `manuscript.md` 与 `audit_summary.json` 是这次开发运行的交付件，不是预制的正式答案，不应直接套用到其他案例。
- 第一次运行的模型与随机设置未报告；第二次运行记录模型和工具，随机设置未报告。
- 官方固定案例、隐藏测试和 A/B 增益由赛事平台独立执行，本目录不声称这些成绩。

文件：

- `input/`：`case.json`、`protocol_notes.txt`、`references.json`、`results_table.csv`
- `manuscript.md`：第一次开发运行生成的稿件
- `audit_summary.json`：第一次开发运行的审计摘要；两处交付路径已归一化为包内相对路径
- `run_record_archived_r2.json`：第一次运行的输入/输出哈希、读取范围、状态和限制
- `run2/`：第二次 ZCode 生成，含 `manuscript.md`、`audit_summary.json`、`run_record_run2.json`、`comparison_runs.json`、`verify_run2.json`
