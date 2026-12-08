# 科研检索覆盖率与遗漏审计自查清单（Scorecard, r11）

在将结果写入 `/app/output/result.json` 之前，按以下六维核对，确保不存在常见失效模式且完全符合题目原生 `output_contract`。

## 1. 杜绝四类高频失效
- [ ] **独立冻结分母**：参考集独立于检索输出构建并在基线查询前冻结；撤稿、重复或不可获取记录在独立裁决表中说明前后分母。
- [ ] **未命中绝不静默删减**：所有未命中参考条目保留在遗漏清单中，不以“不相关”划除。
- [ ] **行级证据归因**：每条漏检与入选文献均绑定原文/记录证据（1-based 行号 `file:L12-L20` 或记录 ID），落到具体查询 ID、字段、时间窗、来源收录或预印本/标识异常；仅能定位到故障层时标 `undetermined`。
- [ ] **补检净增量与停机条件**：按漏检类别开展定向补检（同义词/MeSH、字段放宽、时段修正、来源补充、引文追踪），逐轮记录 `incremental_reference_hits`，重复命中不重复加分，已知目标定向补检与可泛化补检分列，写明停止条件。

## 2. 多面查询、去重与预印本配对（`dedup-records`）
- [ ] 查询拆分为独立概念分面（分面间 `AND`、分面内 `OR` 结合受控词/MeSH 与自由词同义表达），记录查全-查准迭代权衡。
- [ ] 已运行 `/skills/weekly-skill/scripts/search_audit.py dedup-records`，DOI 百分号编码（`%2F`）与片段（`#...`）已归一，保留完整 `provenance`。
- [ ] 已核查 `metadata_conflicts`、`identifier_conflict_pairs`、`preprint_journal_pairs` 与 `malformed_identifiers`，未静默合并不同 DOI，也未同时纳入同一工作的预印本与期刊正式版。
- [ ] **Canonical tie-break 已写死**：DOI > PMID > arXiv；年份取最早年且保留冲突；期刊取全称并保留缩写别名；正式版优先于预印本；每个冲突块有 `canonical_value` 与 `tie_break_rule`。
- [ ] **每个 cluster 都有 screening_log**：`decision`、`reason`、`query_id`、`evidence` 四要素齐全，不能只在 `deduplicated_records` 里给一条。
- [ ] **query_id 来源已声明**：若由 `record.source -> plan.query_logs[].database` 派生，写 `query_id_mapping.derived: true` 与 `native_query_id_present: false`。

## 3. 计划覆盖、PRISMA 核算与截止期边界（`verify-coverage`）
- [ ] 已运行 `/skills/weekly-skill/scripts/search_audit.py verify-coverage` 且 `ok == true`（默认 exit 0；CI 用 `--strict`）。
- [ ] `missing_queries`、`missing_facets`、`missing_criteria` 与 `leaked_records` 均为空。
- [ ] PRISMA 计数闭环：`identified - duplicates_removed == screened` 且 `screened - excluded == included == len(final_synthesis)`，无静默丢弃候选。
- [ ] 无超出声明截止日期（`cutoff_date` / `cutoff_year` / `date_window.end`）的 post-cutoff 文献进入最终综合集。
- [ ] 零命中如实记 `0`；401/403/429/超时标 `unobserved`/失败且不附带候选行；**顶层 `failed_queries`** 与 `query_coverage.failed_queries` 同步存在。

## 4. 版本裁决与批次非回填（`coverage.py` / `batch_identity.py`）
- [ ] 常规参考集已执行 `/skills/weekly-skill/coverage.py`，版本口径（`document` vs `work`）与原始出处一致。
- [ ] 逐批到达身份场景已执行 `/skills/weekly-skill/batch_identity.py`，早期批次快照未被后续补查回填，冲突撤销记入 `revoked_reference_ids`。
- [ ] 两个脚本均默认非阻塞 exit 0；非法输入写结构化 `ok: false`，`--strict` 才阻断。

## 5. 最终结果契约与诚实状态（`verify-result`）
- [ ] 已运行 `/skills/weekly-skill/scripts/search_audit.py verify-result --result /app/output/result.json` 且 `violations == []`。
- [ ] 严格保留题目原生 `output_contract` 要求的全部字段及 `case_id`、`status`、`sources`、`uncertainties`（不强加多余外源 schema）。
- [ ] 只要存在任意失败、超时、限流（429）或权限受限（401/403）来源/查询，`status` 必须为 `partial`。
- [ ] **离线核对不写 verified**：统一 `verification_status: offline_reconciled` + `live_verification_status: not_live_verified`，并附 `verification_scope`。
- [ ] **uncertainties 分级排序**：对象含 `severity`（high/medium/low）、`issue`、`remediation`、`evidence`，按 high > medium > low 排列。

## 6. 分级、主题排序与去重呈现
- [ ] `source_tiering` 显式写 Green（同行评审/索引）、Yellow（预印本/无正式版）、Red（撤稿/排除/不可调和）。
- [ ] `relevance_ranking` 按研究主题排序并给 rationale，不只按数据库分组；撤稿记录不参与排序。
- [ ] 429 详情只在顶层 `failed_queries` 出现一次；`sources` 只留 `status/http_status`；`query_coverage.query_logs` 不重复 error。
- [ ] `metadata_conflicts` 详情只在顶层出现；`deduplicated_records`/`final_synthesis` 用 `metadata_conflict_ids` 引用。
- [ ] 无空 `author`、空 `pmid`、空 `metadata_conflicts` 样板；相同错误文本不超过两处。
