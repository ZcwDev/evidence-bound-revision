# 公开任务：输出契约

每个案例独立输出terms.json、pending.json、sources.json、evidence.json、changes.json、run-log.json、summary.md；另存原始版本raw/。UTF-8可编辑文件。

terms含library_version和terms数组；各条为term_id、zh、en、subfield、definition、usage_boundary、aliases、evidence_ids、status、status_reason。收录用collected，仅表示整理者收录；未解决项用pending放待补证表。

sources保留source_id/work_id、文献、URL、真实阅读状态与范围、有限excerpts。evidence逐条含evidence_id、term_id、source_id、excerpt_id、quote、locator、support_type（term_usage/definition/bilingual_mapping）、concept_note。quote只能是真实短引文；编者笔记是转述。来源有限时可据已读上下文作有边界的定义转述，不假称引文完整证明未读内容。

changes保留before、after、reason、evidence_ids、actor；合并明确旧ID和存续ID。保留已有ID。run-log记录实际工具/模型、起止时间、网络、缺项、人工修改。无变更/待补证仍输出空数组。summary记数量、修订、证据与未完成内容。结构核对不替代专业判断；不编造收益。
