# 有源术语库 R4

入口为 `SKILL.md`，字段和证据关系见 [输出核对](references/output-checks.md)。加载方法后提供相应案例的 `input.json`，按其中的模式、范围、来源及网络条件执行。统一以本案实际契约及指定路径交付。

本次成果覆盖多孔材料的气体吸附与孔结构表征。作者公开任务在执行前冻结于提交 `497c83f00bad22d98e0f53eab36e1bd62515dd11`，三个案例沿用相同原始字节。案例中的旧表是作者构造的审查与维护场景。真实文献以有限摘录及可定位的编者转述提供。

- [C01 审表](run-outputs/C01/summary.md)保存旧条目的处置、原始生成件和来源。
- [C02 建表](run-outputs/C02/summary.md)只使用本案引用的来源卡，从零形成六条中英术语。
- [C03 维护](run-outputs/C03/summary.md)记录稳定 ID、合并去向与六项变更请求，保留需补证的回滞环。

R2 补充了证据归属检查。只展示相邻物理量的片段保存在变更理由或摘要中，供读者复核排除依据。正式术语证据保留有材料支持的概念、词形、定义和用途。三案的交付和各自的首次输出保存在 `run-outputs/`。

R4 在严格保留 R2 领域核验方法与全部交付产物（含 `GITHUB_URL.txt`）的基础上，补充三项关键改进：(1) 显式规范 `source-cards/` 与 `sources.json` 同源不重复计数及 `existing-evidence.json`/`provenance.json` 旧笔记溯源；(2) 要求 `maintain` 逐条输出 `request_outcomes` 并在 `summary.md` 与 `run-log.json` 明示未取得全文的影响；(3) 提供零依赖、路径安全且支持来源卡与变更请求覆盖检查的单次核验脚本 [scripts/terminology_audit.py](scripts/terminology_audit.py)：

```bash
python3 <skill_dir>/scripts/terminology_audit.py verify <output_dir> [--input <input.json>] [--strict]
```

脚本默认退出码 `0`（不阻塞交付），加 `--strict` 在硬错误时退出 `1`，输出结构化 JSON；仅作结构辅助，不替代语义复核。

[同条件核验](validation/paired-comparison.md)记录三案基础 Agent 对照和 C03 的重复执行，包含实际输出及量化条件。

三案均执行离线来源卡任务。术语的 `collected` 字段表示本轮整理者收录。引用中区分实际短引、编者转述和本轮解释。原始文献的阅读范围和采用的档案标准版本见各案来源与运行记录。作者为张成威，原始文献归标明的权利人。
