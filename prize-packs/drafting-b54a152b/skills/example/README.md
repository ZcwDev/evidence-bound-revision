# Synthetic Example (Non-Official)

本目录为原创合成的最小可运行示例，仅用于演示 `/skills/weekly-skill/scripts/drafting_audit.py` 的输入结构与调用方式，**不是**官方固定案例或正式答案。正式运行时必须读取当次真实 `/input/` 材料。

- `sources.json`：合成研究记录、`studies[]` 引文清单、必需核心发现、时间绑定、未报告项与提纲待核实疑问。
- `contract.json`：纯正文交付契约与非空白字符范围。
- `draft.md`：符合全部规则的合成讨论正文（三项审计子命令在 `--strict` 下均返回退出码 `0`）。

## DRF-HO-01（自建开发夹具）

`DRF-HO-01/` 使用原始 `findings[].citation = "Chen et al. (2023)"` schema，不经归一化即可运行 `verify-attribution`。它只用于演示 r7 的引文解析兼容性与三段式讨论稿，不是官方案例、平台 A/B 记录或正式答案。

- `case.json`：自建案例任务。
- `sources.json`：原始来源记录（`findings[].citation`）。
- `discussion.md`：与该来源一致的三段式讨论稿（390 汉字，470 非空白字符）。
- `contract.json`：350–550 非空白字符的纯正文契约。

审计输出保存在 `checks/antigravity-contest-ops-20261205/drafting-b54a152b-r7-rsi/holdout/arm_r7/work/`，不随 `submission/` 打包。
