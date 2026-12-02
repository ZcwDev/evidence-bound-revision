# 输出核对：字段与关联

现场契约优先。默认UTF-8 JSON使用以下字段，保持稳定ID和逐条来源关系；不要额外套一层与契约冲突的聊天响应。

|文件|最低结构|
|---|---|
|terms.json|library_version；terms数组。每条term_id、zh、en、subfield、definition、usage_boundary、aliases、evidence_ids、status、status_reason。|
|pending.json|terms数组，使用相同字段；status=pending，具体说明证据缺口或冲突。|
|sources.json|sources数组；source_id、work_id、书目信息、语言、URL、阅读状态与范围、excerpts（excerpt_id、quote、locator）。可另存prepared/current_reading_scope避免阅读归属混淆。|
|evidence.json|evidence数组；evidence_id、term_id、source_id、excerpt_id、quote、locator、support_type、concept_note。support_type为term_usage/definition/bilingual_mapping。|
|changes.json|changes数组；动作、term_id、before、after、reason、evidence_ids、actor；合并有旧ID和存续ID。建新表也可记录新增，不制造不存在的旧值。|
|run-log.json|实际模式、模型/可得版本、工具、时间、网络、输入和版本、原始输出、修订、缺项及覆盖参数。|
|summary.md|实际收录和待补证数量、完成请求、关键修订、来源去重与阅读边界、未完成部分。|

在输出副本上做关联核验：所有条目ID唯一；引用证据可达；证据中的term_id对应正确条目，quote等于指定excerpts中的实际短引文，不把多个句子拼成不存在的原句。共享摘录通过独立的term-evidence关系引用，不能复制后混淆source_id。

维护有不同状态的入口时，规范化work_id不意味着替代入口已读。缺材料、未读、访问失败与概念不符分别记录。正文定义可为自己的准确转述，证据栏必须清楚指出其依据和实际可读范围。

量纲/对象复核由语义判断完成：长度、体积、质量归一化体积、面积与单位质量面积不同；上/下界是否近似、哪个情境适用、端点是否确切都回到实际来源。程序只能报告数字或词形差异，不能自动证明概念等价。
