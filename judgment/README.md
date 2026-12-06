# 语境判别：使用与复现说明（r5）

本目录是科研写作题“语境判别：AI 特征是否构成编辑问题”（`ai-53cb5f80`）的独立 Skill 包，版本 `r5`，入口为同目录 [SKILL.md](SKILL.md)。

r5 不重做判断协议。它保留 r1 的逐候选二元判断逻辑，只做三件事：

1. 补一条证据源规则：`source_evidence` 只能引用实际读到的 Word 正文、表格、批注、脚注或尾注；`input.json` 的候选 ID、分组和 `scope` 是任务元数据，不能当原文引文。
2. 随包交付确定性 DOCX 提取器、输出契约核验器、真实运行记录和可复现实验材料。
3. 用同一份 8 候选开发样例对照 r1 与 r5：二元判断 8/8 不变，r5 的核验错误从 1 降到 0。

r5 的八项表述是本次独立重写，不是逐字复制 r1；可核验的字段差异在 D06 的 `source_evidence`。不要把二元标签一致当成逐字等价，也不要把它当成官方 A/B 成绩。

## 目录结构

- `SKILL.md`：判断主指令。读取、候选账本、逐项语境判断、输出与自查。
- `references/scorecard.md`：二元决策校准、医学/生态/社会学语境陷阱、严重误伤防线、证据与分组规范。
- `scripts/extract_docx_judgment.py`：纯标准库 DOCX 提取器（`judgment-extract/v4`），读取正文段落、`w:tbl` 表格、`w:highlight` 与黄色 `w:shd`、`word/comments.xml`、脚注/尾注、`candidate_groups` 和重复锚点消歧。
- `scripts/verify_judgment_output.py`：纯标准库输出核验器，检查缺项/重复/虚构 ID、非二元标签、无依据引文、批注遗漏、空泛复抄、整句改写、语种漂移和不诚实状态。默认非阻塞（退出码 `0`，输出结构化 `errors`/`warnings`）；`--strict` 在存在 `errors` 时退出非零。
- `example/DEV-J01/`：自建开发样例，含 DOCX、输入、r1 归档输出、r5 实际输出、两份运行记录和两份核验报告。它不是官方 P01，也不是盲测 A/B 证据。
- `example/RICH-T01/`：合成契约夹具，覆盖表格 `w:tbl`/`w:shd`、原生批注、脚注、分组和重复锚点；它不是模型运行，只验证读取与核验分支。
- `GITHUB_URL.txt`：公开作品链接，第一行指向本包的固定 commit，第二行指向 `SKILL.md`。

## 调用方式

1. 读取本轮实际 `input.json`、共用指令、输出要求和 Word 内的作者委托，确定候选集合、分组、编辑范围、语言和现场输出契约。

2. 建立候选账本并提取原稿。运行时脚本通常挂载在 `/skills/weekly-skill/scripts/`；在本包内自测时用相对路径：

```bash
python3 scripts/extract_docx_judgment.py \
  --input example/DEV-J01/input.json \
  --output example/DEV-J01/extracted.json
```

3. 按 `SKILL.md` 与 `references/scorecard.md` 完成逐项判断，严格沿用现场 `output_contract` 写出结果。

4. 交付前核验：

```bash
python3 scripts/verify_judgment_output.py \
  --output example/DEV-J01/result_r5.json \
  --input example/DEV-J01/input.json \
  --extracted example/DEV-J01/extracted.json
```

默认退出码 `0`，但要逐项消除真实 `errors`；CI 或硬门禁可加 `--strict`。

## M02 运行记录

官方公共 manifest 只提供 C01/C02/C03 的 `input.json` 和共用说明，没有 Word 材料，也没有 P01 公开开发附件。因此本包不能诚实地声称完成官方 P01 运行。可用证据是自建开发样例 `DEV-J01`：

| 项目 | 值 |
| --- | --- |
| 案例 | DEV-J01，计划性监测研究，8 个候选，含同段序数分组 |
| DOCX SHA-256 | `aecfabe3d8adc2389f35e7db65f8ab1aea33e54ba7678688893a5f3153418896` |
| input.json SHA-256 | `93fe28f4a96b029f18052e528dca84187274bce6967a381179fdaf9f2ad753eb` |
| r1 归档运行 | `run_record_archived_r1.json`，模型/随机设置未报告 |
| r5 实际运行 | `run_record_r5.json`，ZCode，`new-provider-7/dp-deepseek-v4.1-flash` |
| r1 核验 | `verify_archived_r1.json`：1 个 error，D06 把 `input.json` 元数据当引文 |
| r5 核验 | `verify_r5.json`：0 error，0 warning |
| 二元判断一致性 | 8/8 相同：D03、D07 应修改，其余应保留 |
| DOCX 分支覆盖 | `RICH-T01` 覆盖表格 `w:tbl`/黄色 `w:shd`、原生批注、脚注、分组和重复锚点；契约夹具核验 0 error，ZCode 第二次实际运行同样 0 error、1 个重复锚点提示 |

`DEV-J01` 是作者自建测试，不含官方案例原文、答案或内部评分标签，不能当作平台 A/B 成绩。r5 的官方增量仍由赛事平台在隐藏案例上执行 A/B 后判定；本包只提供可复现的方法、运行记录和工程核验。

## 与评分维度的对应

| 维度 | r5 提供的证据 |
| --- | --- |
| R1 二元判断 50 | `SKILL.md` 的逐项语境判断与严格二元输出；DEV-J01 上 8/8 与 r1 一致 |
| R2 语境功能与依据 25 | 每项要求语境功能、可回查短引文和位置；证据源规则禁止拿 `input.json` 元数据充引文 |
| R3 编辑边界与保护 15 | 修改项列明只处理对象与不可丢失信息；保留项说明定义、条件、顺序、否定或证据边界 |
| R4 结构化交付 10 | 统一外层字段与逐项字段；核验器检查缺项、重复、虚构 ID 和字段完整性 |
| V 增量 20 | 不在包内自报；由平台隐藏案例 A/B 计算。r5 保持 r1 判断协议，未引入行为换轴 |
| S1 语境化判断 30 | 完整原稿、远距章节、候选账本、规则命中与编辑结论分离 |
| S2 边界保护 30 | 严格二元、不扩候选、不整句改写、混合候选只收紧问题部分 |
| S3 输入与复用 20 | DOCX/表格/批注/脚注读取说明、候选分组、可配置输出契约、提取器与核验器 |
| S4 复现与记录 20 | 版本、依赖、模型/工具/随机设置、输入输出哈希、运行记录、异常与完成状态 |

## 异常与缺失处理

- `input.json` 指向的 DOCX 缺失、损坏或无法解析：提取器输出 `status: "unable_to_judge"` 或 `"partial"`，并给出 `missing_files` / `uncertainties`；最终输出同步降级，不臆造原文。
- 重复锚点缺少批注、高亮或段落线索：记入 `unresolved_anchors` 和 `uncertainties`，不盲取全文第一次命中。
- 分组候选：按 `candidate_groups` 读全成员后只输出一次，不拆成多条。
- 批注：来自 `word/comments.xml`，按 ID 连接锚定范围，原字引用并与正文隔离。
- 现场契约与默认字段不同：以现场 `output_contract` 为准，不覆盖原题的对照、映射或核对表要求。

## 依赖与复现边界

- Python 3.9+ 标准库（`zipfile`、`xml.etree.ElementTree`、`hashlib`、`json`、`re`）。无第三方包、无联网依赖、无个人路径。
- 本包不含 C01—C03 固定案例原稿、答案或内部评分标签；`example/DEV-J01` 是自建开发样例。
- 语义判断仍需完整上下文和专业复核；核验器只检查可定位的工程与契约问题，不能替代判断正确性。引文检查采用去标点、去空白后的子串匹配，通过只证明该字符串在正文中存在，不证明它语义上支持该候选判断。

作者：张成威。本目录方法与说明为本次比赛原创。
