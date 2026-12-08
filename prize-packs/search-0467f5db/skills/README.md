# Reference-Set Coverage & Retrieval Audit Skill (`r11-candidate`)

面向科研文献检索审计的 Agent Skill，支持在冻结独立参考集的前提下完成**跨标识去重与预印本配对检测、多面检索覆盖率复算、逐批身份核验、行级漏检归因、定向补检与 PRISMA 流程核算、显式来源分级与主题排序、以及契约友好的最终交付门禁校验**。

## 相对 r10 的改动

r11 保留 r10 的 `prisma_flow`、`is_preprint`、year/venue 冲突区分、零编造、429 partial 与原生 9 字段，只修盲评缺陷：

1. `failed_queries` 在顶层与 `query_coverage.failed_queries` 同步保留；顶层带 `query_id/source/status/http_status/error/evidence`，嵌套只给 ID。
2. 每个 screening cluster 在 `screening_log` 有独立条目，至少含 `decision/reason/query_id` 和证据指针。
3. `uncertainties` 改为对象并按 `high > medium > low` 排序，每条带 `remediation`：429 retry-after/backoff、publisher record 核对、v1/v2 substantive diff。
4. 显式 `source_tiering`（Green/Yellow/Red）与按主题的 `relevance_ranking`，不再只按数据库分组。
5. `canonicalization_policy` 写明 tie-break：DOI 优先、earliest year、full title over abbreviation、publisher version over preprint；冲突块带 `canonical_value` 与 `tie_break_rule`。
6. 仅离线核对时统一 `verification_status: offline_reconciled` + `live_verification_status: not_live_verified`，不再写 `verified`。
7. `query_id_mapping` 明确 `derived: true` / `native_query_id_present: false`，不冒充 `records.json` 原生字段。
8. 去重重复块：429 详情只在顶层 `failed_queries`，`sources` 只留状态，`query_coverage.query_logs` 不重复 error；`metadata_conflicts` 详情只在顶层，记录内用 `metadata_conflict_ids`；不写空 `author`/`pmid` 样板。

## 目录结构

```text
submission/
├── SKILL.md                  # Agent 调用指令与端到端审计流程（54 行）
├── README.md                 # 本说明文档
├── coverage.py               # 常规参考集覆盖率、版本裁决(identity_reviews)与补检增量审计
├── batch_identity.py         # 逐批到达的命名空间文档键身份核验与历史快照审计
├── scripts/
│   └── search_audit.py       # 去重、计划覆盖/PRISMA/截止期/泄漏检查与 result.json 门禁
├── references/
│   └── scorecard.md          # 对齐评分维度与失效模式的交付前自查清单
└── example/                  # 合成最小调用示例（仅演示接口，非正式案例结果）
    ├── README.md
    ├── sample_records.json
    ├── sample_plan.json
    ├── sample_results.json
    ├── sample_result.json
    ├── sample_coverage_input.json
    └── sample_batch_input.json
```

## 运行环境与依赖

- Python 3.9+，**零第三方依赖**（全部脚本仅使用 Python 标准库）。
- 平台加载后路径位于 `/skills/weekly-skill/`。

## 脚本与调用方式

### 1. 跨标识去重与冲突检测（`scripts/search_audit.py dedup-records`）

```bash
python3 /skills/weekly-skill/scripts/search_audit.py dedup-records \
  --records example/sample_records.json \
  --output /tmp/dedup_out.json
```
- 按规范化 DOI（URL `%2F` 解码、`#fragment`/`?query` 剥离）、PMID、arXiv 去版本号及 `title + year` 去重，保留完整 `provenance`。
- 输出 `metadata_conflicts`（含 `id`、`canonical_value`、`tie_break_rule`）、`identifier_conflict_pairs`、`preprint_journal_pairs`、`malformed_identifiers`。
- 同时输出 `screening_log`（每个 cluster 一条）、`prisma_flow`、`source_tiering`、`canonicalization_policy` 与 `query_id_mapping` 说明；`verification_status` 固定为 `offline_reconciled`。

### 2. 参考集覆盖率与版本裁决（`coverage.py`）

```bash
python3 /skills/weekly-skill/coverage.py example/sample_coverage_input.json /tmp/coverage_out.json
```
- 计算基线、补检与合并覆盖率、遗漏率、逐条命中状态与补检增量；支持 `identity_reviews`（`document` vs `work`）、重名预警、跨窗多 DOI 待定及失败查询的诚实 `null` 口径。
- 非法输入默认写结构化 `{"ok": false, "error": ...}` 并 exit 0；加 `--strict` 才返回非零。

### 3. 逐批候选身份审计（`batch_identity.py`）

```bash
python3 /skills/weekly-skill/batch_identity.py example/sample_batch_input.json /tmp/batch_out.json
```
- 按批次到达顺序追踪命名空间文档键确认、待核项、401/403 `unobserved` 限制及冲突撤销（`revoked_reference_ids`），严禁回填早期批次快照。
- 同样默认非阻塞 exit 0，`--strict` 供 CI 使用。

### 4. 计划覆盖、PRISMA 核算与泄漏门禁（`scripts/search_audit.py verify-coverage`）

```bash
python3 /skills/weekly-skill/scripts/search_audit.py verify-coverage \
  --plan example/sample_plan.json \
  --results example/sample_results.json
```
- 校验 `required_queries`、`required_facets`、`inclusion_criteria`、`exclusion_criteria`、零命中与失败/未观测披露。
- 捕获伪造/畸形 DOI、预印本+期刊版重复纳入、PRISMA 计数丢失、post-cutoff 泄漏、排除/撤稿/未核验泄漏、批次非单调或回填，以及失败时谎报 `complete`。
- 额外给 r11 建议性 warning：`missing_top_level_failed_queries`、`duplicated_error_block`。默认 exit 0。

### 5. 契约友好的最终结果门禁（`scripts/search_audit.py verify-result`）

```bash
python3 /skills/weekly-skill/scripts/search_audit.py verify-result \
  --result example/sample_result.json
```
- 完全兼容原生 `output_contract`（字符串、字符串列表或对象列表形态的 `uncertainties`/`uncertainty` 与 `sources`，支持 `/input/...` 路径）。
- 强制降级（失败/超时/429/401/403）时 `status == "partial"`，同步拦截伪造 DOI、排除/撤稿泄漏、预印本+期刊重复纳入、PRISMA 计数丢失与超截止期泄漏。
- r11 建议性 warning：顶层 `failed_queries` 缺失/未镜像、`screening_log` 缺 cluster 或字段、`uncertainties` 未分级/缺 remediation、缺 Green/Yellow/Red、缺主题排序、缺 tie-break、离线记录写 `verified`、`query_id` 未声明来源、错误文本重复超过两次。
- 默认非阻塞 exit 0；`--strict` 在 `ok == false` 时返回 1。

## 输出契约要点

- 原生 9 字段必须齐全：`case_id`、`status`、`deduplicated_records`、`metadata_conflicts`、`excluded_records`、`final_synthesis`、`query_coverage`、`sources`、`uncertainties`。
- 额外字段（`failed_queries`、`screening_log`、`prisma_flow`、`source_tiering`、`relevance_ranking`、`canonicalization_policy`、`query_id_mapping`、`verification_scope`）只增不改原生语义。
- 同一事实只写一次；任何“离线输入对不上在线 API”的场景都保留 `partial` 与 `not_live_verified`。

## 适用边界与失败处理

- **不替代全文阅读与正式系统综述纳排**：覆盖率仅在冻结参考集和已观测查询窗口内成立。
- **不外推在线全库**：离线或受限接口按实际留存响应与行号核查，缺观测时保留 `null` 与 `partial` 状态，不补造文献。
