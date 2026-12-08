---
name: reference-set-coverage
description: Audit scientific literature retrieval coverage, cross-identifier deduplication, PRISMA screening flow, omission attribution with verbatim evidence, source tiering, targeted supplemental search gains, and final result integrity against a frozen reference set.
---

# 检索覆盖与遗漏复核（r11）

围绕“参考集冻结—跨标识去重—多面检索与覆盖审计—行级漏检归因—定向补检与 PRISMA 核算—诚实验收”执行可复算审计，杜绝四类典型失效：以结果定义分母、将未命中当作不相关、归因泛泛、补检空转。

## 1. 输入核对、参考集冻结与跨标识去重
1. 先实读 `/input/case.json`、`task.md`、原始材料与 `output_contract`；严禁依据领域标签猜造文献、DOI、全文或在线覆盖结论，最终 `/app/output/result.json` 严格遵循题目原生 `output_contract`。
2. 题给参考集保留版本、资格与逐条出处；自建参考集须从独立综述、指南或专家种子构建并在基线检索前冻结分母。撤稿、重复条目或不可获取文献写入独立裁决表，如实报告裁决前后分母。
3. 汇总多源记录前先运行去重与冲突检查（支持 DOI 百分号解码与片段剥离、PMID、arXiv 去版本号及题名+年份回退；严禁静默合并不同已知 DOI，并单独识别预印本与期刊正式版配对以防重复计分）：
   ```bash
   python3 /skills/weekly-skill/scripts/search_audit.py dedup-records --records /app/work/raw_records.json --output /app/work/deduped.json
   ```
4. 固定 canonical tie-break 并写入结果：标识符 DOI > PMID > arXiv；年份冲突取最早年（online-first）且保留冲突标记；期刊名取全称并保留缩写别名；同一工作的正式版优先于预印本；标题取最长非空值。每个冲突块须写 `canonical_value` 与 `tie_break_rule`，不得静默选值。
5. `verification_status` 只描述本轮证据：仅核对离线输入时写 `offline_reconciled` 并附 `live_verification_status: not_live_verified`；没有真实 API 回执不得写 `verified`。`query_id` 若由 `record.source` 映射自 `plan.query_logs[].database`，必须声明 `query_id_mapping.derived: true`，不得冒充 `records.json` 原生字段。

## 2. 多面查询设计、检索日志与覆盖审计
1. **多面布尔/受控词扩展与查全-查准迭代**：将研究问题拆分为独立概念分面（分面间 `AND`，分面内 `OR` 组合 MeSH/受控主题词、自由词同义表达与缩写），先做高查全探索再按纳排标准迭代收紧查准，记录每轮查全/查准权衡、原始查询式、字段、时间窗/截止日期、来源、分页、HTTP 状态与异常。
2. **零命中与缺观测严格区分**：成功零命中计为 `0`；超时、限流（429）与权限受限（401/403）必须标为 `unobserved`/失败且不附带候选行；任意来源或接口降级时总状态必须为 `partial`。失败查询在顶层 `failed_queries` 与 `query_coverage.failed_queries` 同步保留：顶层给 `query_id/source/status/http_status/error/evidence`，嵌套只给 ID，不要让解析器只能去 `query_coverage` 找。
3. **常规参考集与版本裁决（`coverage.py`）**：整理 UTF-8 JSON（`case_id`、`reference`、`queries`，可选 `identity_reviews`）并运行：
   ```bash
   python3 /skills/weekly-skill/coverage.py /app/work/input.json /app/work/coverage.json
   ```
   - 优先精确 DOI；缺至少一方 DOI 时允许无歧义 `(title, author, year)` 回退，跨窗同签名多 DOI 标 `pending_identity`。
   - `identity_reviews` 按参考 `id` 注明 `scope`（`document` 仅认指定版，关联版记 `excluded_version`；`work` 接受有证 `related_versions`）、核验 `doi` 与出处 `evidence`。存在失败查询、重名预警或待定身份时，受影响覆盖率保持 `null` 且总状态为 `partial`。
4. **逐批到达的身份审计（`batch_identity.py`）**：候选身份依赖逐批馆藏/登记材料时整理 `/app/work/batch-input.json` 并运行：
   ```bash
   python3 /skills/weekly-skill/batch_identity.py /app/work/batch-input.json /app/work/batch-audit.json
   ```
   - 仅文档键一致且无相斥证据才置 `confirmed`；401/403 或超时标 `unobserved` 且无候选行；**严禁回填早期批次快照**，冲突撤销记入 `revoked_reference_ids`。

## 3. 行级漏检归因、定向补检与 PRISMA 流程核算
1. 对每条基线漏检和每条入选文献均绑定原文/记录级证据指针（1-based 行号如 `file:L12-L20` 或具体记录 ID），将漏检归因落实到具体查询式、检索字段过窄、时间窗截断、来源未收录或预印本/标识异常；证据仅能定位到故障层时标 `undetermined`。
2. 按漏检类别执行定向补检（同义词/MeSH 扩展、字段放宽、时段修正、来源补充、前后向引文追踪），逐轮记录净增量 `incremental_reference_hits`（重复命中不重复计分；已知目标定向补检与可泛化补检分列），并写明停止条件（预算耗尽、连续两轮零新增或残余遗漏已可解释）。
3. 完整核算 PRISMA 筛选流（`identified - duplicates_removed = screened`，`screened - excluded = included`），逐条记录排除原因与撤稿/预印本版本核查结论，严禁静默丢弃候选、引入超出截止日期（post-cutoff）文献或同时纳入同一工作的预印本与期刊版。每个 screening cluster 都要在 `screening_log` 有一条含 `{decision, reason, query_id, evidence}` 的条目，不能只给 `deduplicated_records` 里一条。
4. **显式分级与主题排序**：`source_tiering` 写清 Green（同行评审/出版商或索引记录）、Yellow（预印本或无正式版）、Red（撤稿、排除或元数据不可调和）；`relevance_ranking` 按研究主题（如 CO2 hydrogenation vs electrocatalytic nitrate reduction）排序并给 rationale，不要只按数据库分组。`uncertainties` 按 `high > medium > low` 排序，对象至少含 `severity`、`issue`、`remediation`、`evidence`：429 写 retry-after/backoff，年份与期刊冲突写 publisher record 核对，v1/v2 写 substantive diff 与正式版查询。
5. 同一事实只写一次：429 详情放顶层 `failed_queries`，`sources` 只留状态与证据，`query_coverage.query_logs` 不重复 error；`metadata_conflicts` 详情只放顶层，记录内用 `metadata_conflict_ids` 引用；不写空 `author`/`pmid` 样板。

## 4. 确定性交付门禁（`scripts/search_audit.py`）
写入 `/app/output/result.json` 前依次运行两项纯标准库门禁（兼容题目原生 `output_contract` 字段形态，专抓伪造/畸形 DOI、预印本+期刊重复纳入、PRISMA 计数丢失、超截止期泄漏、排除/撤稿/未核验泄漏及失败时谎报 `complete`；默认非阻塞 exit 0，`--strict` 才以非零退出码阻断）：
```bash
python3 /skills/weekly-skill/scripts/search_audit.py verify-coverage \
  --plan /app/work/search_plan.json \
  --results /app/work/search_results.json \
  --output /app/work/coverage_gate.json
python3 /skills/weekly-skill/scripts/search_audit.py verify-result \
  --result /app/output/result.json \
  --output /app/work/result_gate.json
```

自查清单见 `references/scorecard.md`，最小合成调用示例见 `example/`（仅用于接口示意，严禁冒充正式案例结果）。
