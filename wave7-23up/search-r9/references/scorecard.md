# 科研检索覆盖率与遗漏审计自查清单（Scorecard, r9）

在将结果写入 `/app/output/result.json` 之前，按以下六维核对，确保不存在常见失效模式。

## 1. 杜绝四类高频失效

- [ ] **不以结果定义分母**：分母来自独立的冻结参考集（保留 `reference_sha256` 与原始出处），未用本次检索命中结果反推应检文献。
- [ ] **不把未命中当作不相关**：参考集内未命中文献全部显式列为 `missed` 或 `no_verified_match`，不得静默删减。
- [ ] **漏检归因落到具体证据**：每条漏检指明具体查询 ID、检索字段、时间窗、来源库收录或标识冲突；仅能定位到故障层时标注 `undetermined`。
- [ ] **补检有净增量或明确停机**：逐轮记录 `incremental_reference_hits`，重复命中不重复加分；定向已知文献补检与泛化补检分列；记录停止条件。

## 2. 标识归一化、去重与元数据冲突（`dedup-records`）

- [ ] 已对多源记录运行 `scripts/search_audit.py dedup-records`。
- [ ] URL 百分号编码 DOI（如 `%2F`）已正确还原，浏览器片段（`#...`）与无关查询参数已单独剥离。
- [ ] 所有记录与 `provenance` 中的 `year` 均为整型 `int`（或 `null`），不存在字符串化年份（如 `"2024"`）。
- [ ] 存在未解决元数据冲突（`has_metadata_conflicts: true`）的记录未同时标记 `verified: true`，而是明确标记 `verification_status: "verified_with_conflict"`（不置 `verified: true`）或 `verified: false`。
- [ ] 所有 `metadata_conflicts` 与 `identifier_conflict_pairs` 均已核查并在报告中说明。

## 3. 计划覆盖、排除泄漏与观测边界（`verify-coverage`）

- [ ] 已运行 `scripts/search_audit.py verify-coverage --plan ... --results ... --base-dir ...` 且 `ok == true`。
- [ ] `missing_queries`、`missing_facets`、`missing_criteria` 均为空。
- [ ] `zero_hit_queries` 与 `failed_queries` 如实披露；401/403/超时均记为 `unobserved`/失败且无候选行，未冒充成功零命中。
- [ ] `leaked_records` 为空：无 `excluded`、`retracted`、`unverified`、`excluded_version` 或 `pending_identity` 记录进入最终综合集。

## 4. 版本裁决与批次时序非回填（`coverage.py` / `batch_identity.py`）

- [ ] 常规参考集已执行 `coverage.py`，版本口径（`document` vs `work`）与原始出处一致，无未决重复参考项（`potential_reference_duplicates`）。
- [ ] 逐批到达身份场景已执行 `batch_identity.py`，早期批次快照未被后续补查或迟到证据回填，冲突撤销（`revoked_reference_ids`）已记录。

## 5. 证据指针精确性

- [ ] 行号证据指针全部采用 **1-based**（`file:L<start>-L<end>`，无 `L0`、无倒置区间、无越界行号），并经读回验证无 off-by-1 偏移。
- [ ] JSON 证据优先使用精确 RFC 6901 JSON Pointer（`file.json#/path/0`）并通过 `--base-dir` 校验。

## 6. 结构化不确定性与结果契约（`verify-result`）

- [ ] 已运行 `scripts/search_audit.py verify-result --result /app/output/result.json --base-dir ...` 且退出码为 `0`。
- [ ] `uncertainties` 为非空对象数组，每项包含 `{id, category, severity, affected_ids, description}`（`severity` 属于 `low|medium|high|critical`），无纯字符串条目。
- [ ] 只要存在任意失败、超时、限流（429）或权限受限（401/403）的数据库/接口，`status` 必须为 `partial`（严禁报 `complete`）。
