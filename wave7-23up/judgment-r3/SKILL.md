---
name: context-grounded-editing-judgment
description: Use when reviewing an existing list of flagged expressions in a scientific Word manuscript to decide which need editing and which serve a necessary contextual function, without rewriting the manuscript.
---

# 语境判别：逐候选决定与保护依据（r3）

对既定候选作语境编辑判断，交付可回查的候选判断表，不产出改写稿，不据此推断作者或模型来源。

## 1. 确定性读取与候选账本

先运行 `scripts/extract_docx_judgment.py --input <input.json> --output <extracted.json>`（纯 Python 3 标准库；所有相对路径均相对 `input.json` 解析，禁止按当前工作目录猜测）。

- **共用指令与范围留痕**：自动读取并记录 `common_instructions_log`（`common_task` / `common_output` / `common_instructions`）及 `candidate_ledger_check`，确认非候选段落仅作只读上下文，不向清单外增补候选。
- **格式与部件区分**：显式区分 `w:highlight` 与 `w:shd`（及二者叠加）；按正文段落与表格实际顺序读取；独立提取原生批注（`word/comments.xml`，保留 `comment_id`、`author`、`anchored_text` 与 `is_comment: true`）并严格与正文隔离；提取脚注（`word/footnotes.xml`）与尾注（`word/endnotes.xml`），按精确 XML ID 归属并核验 ID 与出现顺序是否一致。
- **分组归并与重复锚点消歧**：`candidate_groups` 将同段多成员归为单一 `candidate_id` 时，完整读取各成员后仅输出一次，严禁拆分。锚点在正文重复出现时，结合编号、段落、邻文、高亮与批注消歧，并在 `competing_occurrences` 留存竞争段落原文，严禁盲取全文首次命中。
- **异常诚实降级**：遇缺文件、损坏 DOCX、无法消歧的锚点或数量冲突时，准确记录路径与影响；可确认项照常完成，无法读取项写入外层 `uncertainties`，`status` 标为 `partial` 或 `unable_to_judge`，绝不臆造原文或默认判 `应保留`。

## 2. 逐项语境判断

逐项先识别候选在当前段落及远距章节（研究问题、方法、结果、局限、引文或伦理说明）中承载的命题或组织功能，再判断是否存在具体编辑问题（详查 [核对表与误伤防线](references/scorecard.md)）：

| 核对维度 | 判断时必须回答的问题 |
| --- | --- |
| 信息与章节功能 | 是无信息套话/空泛升格/重复包装，还是定义、导航或明确章节任务？ |
| 逻辑与比较 | 转折/因果/强调是否连接真实命题？比较基准与研究设计是否支持该力度？ |
| 顺序与并列 | 序数枚举是否对应独立内容或不可颠倒的步骤？形式有序数不自动构成问题。 |
| 证据与范围 | 限定、否定、未开展状态、例外、脚注/尾注或引文归属是否不可替代？ |
| 范围与锁定 | 候选中仅哪部分可处理？作者批注锁定内容与正常学术功能如何保护？ |

- **应修改**：指出可定位的具体问题（无证据拔高、空泛套话、观察性研究过度因果外推、结构失配等），处理方向仅收紧问题部分并列明不得丢失的事实、定义、否定、顺序或证据边界。
- **应保留**：指出不可替代的学术功能并提供原文依据，不得仅以“常见”“作者已写”或人为平衡标签作为理由，也不得因“像 AI 词”判错。
- **严格二元**：每个可判断候选只输出 `应修改` 或 `应保留`，禁用第三类结论；仅在条件完整满足时引用规则编号。

## 3. 输出契约与交付前校验

统一外层字段：`case_id`、`result`、`evidence`、`status`、`uncertainties`；`evidence` 建议包含 `common_instructions_log` 与 `candidate_ledger_check`。`result` 每项包含：`candidate_id`、`observed_feature`、`judgment`、`context_function`、`source_evidence`、`handling_direction`。

- **结构化原文证据（强制）**：`source_evidence` 必须为非空对象数组 `[{location, quote, is_comment?, comment_id?, author?}]`，禁止扁平字符串；至少包含一条正文/表格/注脚原文短引文，禁止编造引文或把指令写成证据。
- **原生批注完整引用与隔离**：若候选存在锚定原生批注，每条关联批注都必须在 `source_evidence` 中原字引用（含 `is_comment: true`、`comment_id` 与 `author`），且 `handling_direction` 必须声明非正文隔离护栏（如“批注非正文，仅作只读约束，与正文隔离”）。
- **竞争段落消歧留痕**：若重复锚点存在 `competing_occurrences`，`source_evidence` 必须原字引用竞争段落上下文（不能仅复述共享锚点词），使消歧可审计。
- **禁止整句改写**：`observed_feature` 与 `context_function` 不得复抄；`handling_direction` 只写编辑动作与保护边界，严禁给出整句替换稿（禁用“改为：”“替换为：”“重写为：”等）或候选外建议。

交付前必须运行确定性校验并确保退出码为 `0`：

```bash
python3 scripts/verify_judgment_output.py --output <output.json> --input <input.json> --extracted <extracted.json>
```

## 4. 可复用运行记录

保留输入文件与 DOCX 的 SHA-256（提取脚本自动计算）、Skill 版本（`r3`）、实际模型/工具设置、读取范围、校验报告与完成状态；未获取参数标注“未报告”，不补造。开发自检不冒充平台 A/B，也不声称未经同条件对照测得的增益。完整复现与异常处理见 [README.md](README.md)。
