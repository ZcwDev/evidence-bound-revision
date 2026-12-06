---
name: reference-set-coverage
description: Audit literature retrieval coverage, deduplication, and missed records against a frozen independent reference set, explain omissions with verified 1-based evidence pointers, measure supplemental search gains, and enforce strict result-contract integrity.
---

# 检索覆盖与遗漏复核（r9）

本 Skill 用于围绕“参考集构建—去重与冲突核查—覆盖率测量—漏检归因—定向补检—结果验收”完成可复算的科研检索审计，杜绝四类典型失效：以结果定义分母、将未命中当作不相关、归因泛泛、补检空转。

## 1. 输入核对、标识归一化与去重

1. 先读实际 `/input/case.json`、`task.md`、指定材料与 `output_contract`，严禁依据领域标签猜造文献、全文或在线覆盖结论。
2. 采用题给参考集时保留版本、资格与逐条出处；自建时从独立综述/指南/专家种子建立并在基线检索前冻结分母。不可解的资格变更（撤稿、重复条目、不可获取）写入单独裁决表并报告前后分母。
3. 汇总记录前先运行 `scripts/search_audit.py dedup-records` 去重并核查跨源元数据冲突（年份、作者、期刊、标识符）：
   ```bash
   python3 /skills/weekly-skill/scripts/search_audit.py dedup-records --records /app/work/raw_records.json --output /app/work/deduped.json
   ```
   - **URL 编码与片段剥离**：先剥离浏览器片段 `#...` 与无关查询参数，再对 `%2F` 等百分号编码解码还原真实 DOI；不得静默合并不同已知 DOI。
   - **类型与冲突口径**：所有记录及 `provenance` 中的 `year` 必须统一为整型 `int`（或 `null`），严禁字符串化年份；存在未解决元数据冲突（`has_metadata_conflicts: true`）时，禁止同时标记 `verified: true`，必须设为 `verification_status: "verified_with_conflict"`（不置 `verified: true`）或 `verified: false` 直至冲突裁决完成。

## 2. 检索日志与两类覆盖审计脚本

保留基线与补检的原始查询式、字段、时间窗、来源、日期、分页范围、HTTP 状态与异常；成功零结果计为 `0`，超时、限流（429）及权限受限（401/403）必须记为 `unobserved`/失败，严禁冒充零命中或附带候选行。

### A. 常规参考集与版本裁决（`coverage.py`）

整理 UTF-8 JSON（顶层 `case_id`、`reference`、`queries`，可选 `identity_reviews`）并执行：
```bash
python3 /skills/weekly-skill/coverage.py /app/work/input.json /app/work/coverage.json
```
- 优先精确 DOI；仅缺至少一方 DOI 时允许无歧义 `(title, author, year)` 回退；跨窗同签名多 DOI 标 `pending_identity`。
- `identity_reviews` 按参考 `id` 注明 `scope`（`document` 仅认指定版本，关联版记 `excluded_version`；`work` 接受有证 `related_versions`）、核验 `doi` 与出处 `evidence`。存在失败查询、重名预警或待定身份时，受影响覆盖率保持 `null` 且总状态为 `partial`。

### B. 逐批到达的候选身份审计（`batch_identity.py`）

依赖逐批到达的馆藏/登记材料且需保留历史快照时，整理 `/app/work/batch-input.json` 并执行：
```bash
python3 /skills/weekly-skill/batch_identity.py /app/work/batch-input.json /app/work/batch-audit.json
```
- 仅文档键一致且无相斥证据才置 `confirmed`；401/403 或超时标 `unobserved` 且无候选行；**严禁回填早期批次快照**，后续补查或冲突撤销（`revoked_reference_ids`）仅反映在到达批次及之后。

## 3. 漏检归因与定向补检

1. 对每条基线漏检做行级反证，落实到具体查询式、字段、时间窗、来源收录或标识异常；仅能定位到故障层时标 `undetermined`。
2. **证据指针精确校验**：行号指针必须采用 **1-based**（`file:L<start>-L<end>`，严禁 `L0` 或手算偏移），JSON 优先使用 RFC 6901 指针（`file.json#/path/0`），并在写入前读回核对真实行号/节点。
3. 按漏检类别设计定向补检并逐轮记录净增量；重复命中不重复计分，已知目标定向补检单列，写明停止条件。

## 4. 覆盖完整性与交付门禁（`scripts/search_audit.py`）

写入 `/app/output/result.json` 前必须通过两项确定性门禁（纯 Python 3 标准库）：

1. **计划覆盖、泄漏与时序检查**：核对必需查询/分面/纳排标准、零命中与失败披露、排除/撤稿/未核验泄漏、整型 `year`、冲突核验状态、1-based 证据指针与批次非回填：
   ```bash
   python3 /skills/weekly-skill/scripts/search_audit.py verify-coverage \
     --plan /app/work/search_plan.json --results /app/work/search_results.json \
     --base-dir /input --output /app/work/coverage_gate.json
   ```
2. **最终结果契约检查**：校验 `case_id`、`status`、`sources`、结构化 `uncertainties`（每项必须为 `{id, category, severity, affected_ids, description}` 对象，禁止纯字符串）、整型 `year`、冲突核验口径及降级强制 `partial`：
   ```bash
   python3 /skills/weekly-skill/scripts/search_audit.py verify-result \
     --result /app/output/result.json --base-dir /input --output /app/work/result_gate.json
   ```

自查清单见 `references/scorecard.md`，最小合成调用示例见 `example/`（仅用于接口示意，严禁冒充正式案例结果）。
