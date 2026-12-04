# 可复跑 LaTeX：使用说明

版本 R4。把本目录作为独立 Skill 加载；入口为 `SKILL.md`，相对参考 `references/build-checks.md`。适用于依据科研材料生成、修订和编译 TeX 工程，核对公式、表格、引用、模板与真实交付。R4 在 R3 基础上只增加结果 JSON 的机器可读来源映射要求；其余方法不变。

调用示例：“依据给定材料修订 main.tex，保护数值、公式含义和标签，修复实际编译错误，按模板完成引用收敛，交可编辑工程、真实 PDF/预览及原输出契约要求的结果 JSON。”

输入为实际 `case.json`、任务、TeX 工程或研究材料、模板、书目、图像及输出契约。Skill 不自带编译器，不假设个人目录；使用现场提供的 TeX 引擎、书目程序及 PDF 工具。文本资源无需第三方库或网络。依赖缺失时记录实际错误与已完成范围，不虚构成功。结果 JSON 中原契约字段保持不变；对每个相对原稿变化的数值，按 `SKILL.md` 第 5 节增加 `source_map`，写清来源文件、行号、逐字引文和可复算推导。

## 最小调用示例

`example/` 是一个自建的最小可编译工程，不是官方案例：

- 输入：`example/case.json`、`example/task.md`、`example/main.tex`、`example/review-signoff.md`。
- 调用：在 `example/` 目录执行
  `mkdir -p build && tectonic --only-cached --untrusted --keep-logs --outdir build main.tex`。
- 示意输出：`example/result.example.json`，其中 `source_map` 指向签核记录的实际行号与逐字引文；实际编译产物为 `example/build/main.pdf`。

示例只展示输入、调用和输出字段的连接方式；实际任务必须读取现场材料，不得照搬示例数值、行号或判断。准确源码也允许原样保留，重点是完成任务及可复核性。

## 配套检查工具

- `references/output-checklist.md`：交付前逐项自查清单。
- `references/scorecard.md`：按公开评分维度整理的本包证据位置，不自评分数。
- `scripts/check_result.py`：校验 `result.json` 的契约字段、`source_map` 完整性和签核行/引文一致性。示例：

  `python3 scripts/check_result.py result.json review-signoff.md`

该脚本只做机械检查，不判断科学正确性；正式评分仍由平台执行。

完成前自查：指定入口和模板正确；所有必要依赖已交；公式/数据/引用及科学边界一致；最后一轮编译真实成功；产物确实来自最终源码；预览逐页核对；JSON 契约完整；每个变更数值的来源行、引文和推导可复核；实际未决项与状态一致。

边界：不能认证研究真伪、代替科学判断或在缺材料时补造引用；不依靠固定案例答案。正式执行器记录 A/B 和评分，本包不宣称未经测量的增益。作者：张成威；方法与开发示例为本次比赛原创，运行接口遵循公开题面及契约。
