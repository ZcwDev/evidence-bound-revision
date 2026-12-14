# 输出核对：字段与关联

现场契约优先。默认UTF-8 JSON使用以下字段，保持稳定ID和逐条来源关系；不要额外套一层与契约冲突的聊天响应。

|文件|最低结构|
|---|---|
|terms.json|library_version；terms数组。每条term_id、zh、en、subfield、definition、usage_boundary、aliases、evidence_ids、status、status_reason。|
|pending.json|terms数组，使用相同字段；status=pending，具体说明证据缺口或冲突。|
|sources.json|sources数组；source_id、work_id、书目信息、语言、URL、阅读状态与范围、excerpts（excerpt_id、quote、locator）。可另存prepared/current_reading_scope避免阅读归属混淆。|
|evidence.json|evidence数组；evidence_id、term_id、source_id、excerpt_id、quote、locator、support_type、concept_note。support_type为term_usage/definition/bilingual_mapping。|
|changes.json|changes数组；动作、term_id、before、after、reason、evidence_ids、actor；合并有旧ID和存续ID；排除邻近混淆物理量可记excluded_excerpt_refs。maintain模式附request_outcomes逐条覆盖change-requests.json全部请求ID（resolved/pending/unfinished）。建新表也可记录新增，不制造不存在的旧值。|
|run-log.json|实际模式、模型/可得版本、工具、时间、网络、输入和版本、原始输出（raw/）、修订、缺项及未取得全文的影响（missing_or_limited）、覆盖参数。|
|summary.md|实际收录和待补证数量、完成请求、关键修订、来源去重与阅读边界、未取得全文的影响、未完成部分。|

在输出副本上做关联核验：所有条目ID唯一；引用证据可达；证据中的term_id对应正确条目，quote等于指定excerpts中的实际短引文，不把多个句子拼成不存在的原句。共享摘录通过独立的term-evidence关系引用，不能复制后混淆source_id。

维护有不同状态的入口时，规范化work_id不意味着替代入口已读。`source-cards/`与`sources.json`是同一材料的阅读版与结构化版，不得重复计数；审表与维护时须联查`existing-evidence.json`与`provenance.json`，无学术来源的旧笔记转`pending.json`并在`changes.json`留痕。四类状态严格区分：`missing`（未提供）、`unread`（已有未读）、`access_failed`（实际访问失败）、`concept_mismatch`（证据支持另一概念）；标记为`unread`/`missing`/`access_failed`的入口不得被当作已读原文引文来源。正文定义可为自己的准确转述，证据栏必须清楚指出其依据和实际可读范围。

量纲/对象复核由语义判断完成：长度、体积、质量归一化体积、面积与单位质量面积不同；上/下界是否近似、哪个情境适用、端点是否确切都回到实际来源。程序（`scripts/terminology_audit.py`）只能报告结构、回指、引文与请求覆盖差异，不能自动证明概念等价。
