# 有据成稿：学术论文写作（R7）

本目录是科研写作题“学术论文写作”（`challenge-308a6fdc`）的独立 Skill 包，版本 `r7`，入口为 [SKILL.md](SKILL.md)。

R7 不修改 R2 的写作协议。它保留 R2 的材料驱动写作、事实底稿、引用核对和交付边界，只补三件事：

1. 随包交付一份真实开发运行记录：输入材料、稿件、审计摘要、哈希和状态；
2. 补可复用的交付前清单、评分维度对照、最小接口示例和零依赖一致性脚本；
3. 把“哪些证据能支持哪个评分维度”写成可核对的文件位置，不用文字自述代替运行证据。

## 目录结构

- `SKILL.md`：写作主指令，与 R2 行为一致。读取材料、建立事实与来源映射、组织正文、交叉核对、按现场契约交付。
- `references/artifacts.md`：Word / Markdown / LaTeX / PDF 预览产物与版面复核参考。
- `references/output-checklist.md`：交付前逐项自查清单，覆盖数值、统计口径、引用、声明、锁定段和异常。
- `references/scorecard.md`：公开评分维度与本包证据位置对照，不自评分、不声称未经平台测量的增益。
- `scripts/check_manuscript_consistency.py`：零第三方依赖的三向一致性脚本。适用于现场契约包含 `evidence_map` 的运行，检查来源文件、逐字引文、`case_id`、交付文件和文内引用对齐。
- `example/MS-HO-01/`：自建开发案例的两次运行归档，含输入、第一次 `manuscript.md`/`audit_summary.json`、第二次 `run2/` 与稳定性对比。
- `example/EX-MANUSCRIPT-R7-001/`：合成最小接口示例，用于演示 `evidence_map` 契约和脚本；含 `script_report.json`，不含正式案例原稿或答案。

## 调用方式

1. 读取现场 `case.json`、`task.md`、输出契约、研究记录、原始数据表、文献条目、图表和已有稿件/模板，确认动作类型、语言、章节范围、锁定内容和必填字段。
2. 按 `SKILL.md` 从有效材料提取事实，区分独立样本与技术重复，记录来源文件和实际定位；需要计算时实际执行并留痕。
3. 生成可编辑主稿与现场契约要求的 `result.json`；如契约包含 `evidence_map`，逐条写入来源文件、定位、逐字引文、推导和引用键。
4. 交付前按 `references/output-checklist.md` 核对；契约包含 `evidence_map` 时运行：

```bash
python3 scripts/check_manuscript_consistency.py \
  --result example/EX-MANUSCRIPT-R7-001/result.example.json \
  --input-dir example/EX-MANUSCRIPT-R7-001 \
  --manuscript example/EX-MANUSCRIPT-R7-001/manuscript.example.md \
  --case-id EX-MANUSCRIPT-R7-001
```

该例返回 `passed: true`、4/4 逐字引文匹配、0 issues。

脚本边界：只识别 `[Ref-X]` 或同名 key 形式的文内引用；数字引用 `[1]`、作者-年份等格式不会被当作引用对齐证据，需人工核对。脚本按 `case_id`、`deliverable`、`preserved_facts`、`evidence_map`、`change_log`、`status`、`uncertainties` 七个常见字段检查；现场契约字段不同时不要强跑，按实际契约人工核对并记录差异。

## 开发运行记录

`example/MS-HO-01/` 是自建开发案例的两次运行归档：回顾性观察性队列，合成数据，任务是生成完整 IMRaD 稿件和审计摘要。它不是官方固定案例，也不是平台 A/B 成绩。

| 项目 | 值 |
| --- | --- |
| 案例 | MS-HO-01，自建开发案例，合成队列数据 |
| Skill 版本 | R2 写作协议（R7 的 `SKILL.md` 与其一致） |
| `SKILL.md` SHA-256 | `0d8d082594ecc899971348d66f21309ed088b55d2294bd80d3fb072937935f61` |
| `case.json` SHA-256 | `0de35372ee8e3616858ef54f2e95de9c9932fafa779c67f5d6d67f8e8f6c6cb1` |
| 第一次 `manuscript.md` SHA-256 | `320300548f38ac6fdf0c3c34311beba7b07b8e21bc605bb4b651dfc19b468587` |
| 第一次 `audit_summary.json` SHA-256 | `84fb7d36e0f31e579dd56a0eb4548342ec76c2c4a8607a69f6a3796486669a52` |
| 第二次 `run2/manuscript.md` SHA-256 | `0cc51f64cc83978ba687ba7dcd482298c9feeb93ee3882e86d6bfc308e7fdd75` |
| 第二次 `run2/audit_summary.json` SHA-256 | `481fddd84cd7e4fbf87d7f38e0660c9c467a945f895ee3695bd9c664ba5b04b6` |
| 模型 / 随机设置 | 第一次未报告；第二次 ZCode，`new-provider-7/dp-deepseek-v4.1-flash`，随机设置未报告 |
| 状态 | 第一次 `completed_with_documented_gaps`；第二次 `completed` |

运行记录还列出 `protocol_notes.txt`、`references.json`、`results_table.csv` 的哈希。`audit_summary.json` 的交付路径已归一化为包内相对路径，事实内容和状态未改。

两次运行使用同一组输入，关键队列与效应数值一致（312/22/290、142/148、7/283、18.1%/26.9%、aOR 0.62、95% CI 0.41–0.94、p=0.024、LOS 6.4/7.9 天）；第二次的 preserved facts 13 条、evidence map 19 条、gaps 15 条，比第一次更细。正文措辞不同，属于正常生成差异。

R2 的审计摘要使用 `preserved_facts` / `sources` 结构，R3 脚本面向 `evidence_map` 结构；本包不声称脚本在 MS-HO-01 上运行过。脚本的行为证据来自 `example/EX-MANUSCRIPT-R7-001/` 的合成示例。

## 依赖与复现边界

- 方法文本与一致性脚本仅依赖 Python 3.9+ 标准库，无第三方包、无联网依赖。
- 生成 `.docx` 或 PDF/PNG 预览时，优先使用运行环境预装的 `python-docx`、LibreOffice（`soffice`）和 Poppler（`pdftoppm`）；依赖缺失时记录受限项，不伪造文件或渲染日志。
- 不依赖作者个人文件、凭据或隐藏案例；不预制正式案例答案。
- 本包不替代专业同行评议或实验真实性认证；平台固定案例和 A/B 增益由平台独立记录。

## 公开链接

见 `GITHUB_URL.txt`；第一行指向本包的固定 commit，第二行指向 `SKILL.md`。

作者：张成威。本目录方法与说明为本次比赛原创。
