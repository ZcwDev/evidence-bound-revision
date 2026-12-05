---
name: reference-set-coverage
description: Audit literature retrieval coverage, deduplication, and missed records against a frozen independent reference set, explain omissions with line-level evidence, measure supplemental search gains, and verify final result integrity.
---

# 检索覆盖与遗漏复核（r8）

本 Skill 用于围绕“参考集构建—去重与冲突核查—覆盖率测量—漏检归因—定向补检—结果验收”完成可复算的科研检索审计，杜绝四类典型失效：以结果定义分母、将未命中当作不相关、归因泛泛、补检空转。

## 1. 输入核对与参考集冻结

1. 先读实际 `/input/case.json`、`task.md`、指定材料与 `output_contract`，严禁依据领域标签猜造文献、全文或在线覆盖结论。
2. 采用题给参考集时保留版本、资格与逐条出处；需自建时从独立综述、指南或专家种子建立，在基线检索前冻结分母并留存原始定位。
3. 在冻结参考集或汇总检索记录前，先运行 `scripts/search_audit.py dedup-records` 去重并核查跨源元数据冲突（年份、作者、期刊/会议、标识符冲突），不得静默合并不同已知 DOI：
   ```bash
   python3 /skills/weekly-skill/scripts/search_audit.py dedup-records --records /app/work/raw_records.json --output /app/work/deduped.json
   ```
4. 无法解决的资格变更（撤稿、重复条目、不可获取）写入单独裁决表，报告变化前后的分母。

## 2. 检索日志与两类覆盖审计脚本

保留基线与补检的原始查询式、字段、时间窗、来源、日期、分页范围、HTTP 状态与异常；离线记录保存实际行号，无结果、超时、限流（429）及权限受限（401/403）分别如实记录。

### A. 常规参考集与版本裁决（`coverage.py`）

适用常规 DOI 检索及可从独立来源预先冻结的正式版/预印本裁决。将真实数据整理为 UTF-8 JSON（顶层 `case_id`、`reference`、`queries`，可选 `identity_reviews`），执行：
```bash
python3 /skills/weekly-skill/coverage.py /app/work/input.json /app/work/coverage.json
```
- **匹配与冲突**：优先精确 DOI；仅缺至少一方 DOI 时允许无歧义的 `(title, author, year)` 回退。跨窗口同签名出现多个 DOI 时标记 `pending_identity` 并列出 `candidate_dois`，不得强行计入命中。
- **版本裁决（`identity_reviews`）**：按键为参考 `id` 记录 `scope`（`document` 仅认指定版本，关联版本记 `excluded_version`；`work` 接受有证 `related_versions` 为 `reviewed_version`）、核验 `doi` 及出处 `evidence`。
- **缺观测与待定**：失败或无返回行的查询记入 `incomplete_queries` 且观测值为 `null`；存在 `potential_reference_duplicates` 或 `identity_pending` 时，受影响的覆盖率/增量保持 `null` 且总状态为 `partial`。

### B. 逐批到达的候选身份审计（`batch_identity.py`）

当候选身份依赖逐批到达的馆藏/登记材料且需保留各批历史快照时，整理 `/app/work/batch-input.json`（含 `reference` 的命名空间 `keys` 与 `evidence`，以及按到达顺序排列的 `batches`），执行：
```bash
python3 /skills/weekly-skill/batch_identity.py /app/work/batch-input.json /app/work/batch-audit.json
```
- 仅文档键一致且无相斥证据才置 `confirmed`；401/403 或超时必须标为 `unobserved` 且无候选行；后续批次出现冲突标识时保留待核并记录 `revoked_reference_ids`，不改写早期快照。

## 3. 漏检归因与定向补检

1. 对每条基线漏检做行级反证，落实到具体查询式、检索字段、时间窗、来源收录或标识异常；证据仅能定位到故障层时标记 `undetermined`。
2. 按漏检类别设计定向补检（同义词扩展、字段放宽、时段修正、来源补充、引文追踪），逐轮记录新增命中与边际收益；重复命中不重复计分，已知目标定向补检单独列示。
3. 明确停止条件（预算耗尽、连续两轮零新增或残余遗漏已可解释）。

## 4. 覆盖完整性与交付门禁（`scripts/search_audit.py`）

写入 `/app/output/result.json` 前必须通过两项确定性校验（均仅依赖 Python 3 标准库）：

1. **计划覆盖与泄漏检查**：核对所有必需查询、检索分面（facets）、纳排标准是否落实，零命中与失败查询是否如实披露，且最终综合集中无被排除、撤稿或未核验记录泄漏：
   ```bash
   python3 /skills/weekly-skill/scripts/search_audit.py verify-coverage \
     --plan /app/work/search_plan.json \
     --results /app/work/search_results.json \
     --output /app/work/coverage_gate.json
   ```
2. **最终结果契约检查**：校验 `case_id`、`status`、`sources`、`uncertainties`，并强制任何数据库/接口失败、限流或超时时 `status` 必须为 `partial`（禁止报 `complete`）：
   ```bash
   python3 /skills/weekly-skill/scripts/search_audit.py verify-result \
     --result /app/output/result.json \
     --output /app/work/result_gate.json
   ```

自查清单见 `references/scorecard.md`，最小合成调用示例见 `example/`（仅用于接口示意，严禁冒充正式案例结果）。
