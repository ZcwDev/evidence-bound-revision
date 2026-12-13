# 科研检索覆盖率与遗漏审计自查清单（Scorecard）

在将结果写入 `/app/output/result.json` 之前，按以下五维核对，确保不存在常见失效模式。

## 1. 杜绝四类高频失效

- [ ] **不以结果定义分母**：分母来自独立的冻结参考集（保留 `reference_sha256` 与原始出处），未用本次检索命中结果反推应检文献。
- [ ] **不把未命中当作不相关**：参考集内未命中文献全部显式列为 `missed` 或 `no_verified_match`，不得静默删减。
- [ ] **漏检归因落到具体证据**：每条漏检指明具体查询 ID、检索字段、时间窗、来源库收录或标识冲突；仅能定位到故障层时标注 `undetermined`。
- [ ] **补检有净增量或明确停机**：逐轮记录 `incremental_reference_hits`，重复命中不重复加分；定向已知文献补检与泛化补检分列；记录停止条件。

## 2. 去重与元数据冲突（`dedup-records`）

- [ ] 已对多源记录运行 `scripts/search_audit.py dedup-records`。
- [ ] 合并后的每条规范记录均保留完整来源 `provenance`。
- [ ] 所有 `metadata_conflicts`（年份、作者、期刊/会议不一致）与 `identifier_conflict_pairs`（同题名+年份但不同已知 DOI/PMID/arXiv ID）均已核查并在报告中说明。

## 3. 计划覆盖与排除泄漏（`verify-coverage`）

- [ ] 已运行 `scripts/search_audit.py verify-coverage --plan ... --results ...` 且 `ok == true`。
- [ ] `missing_queries`、`missing_facets`、`missing_criteria` 均为空。
- [ ] `zero_hit_queries` 与 `failed_queries` 如实披露，未静默省略。
- [ ] `leaked_records` 为空：无 `excluded`、`retracted`、`unverified`、`excluded_version` 或 `pending_identity` 记录进入最终综合集。

## 4. 版本裁决与批次审计（`coverage.py` / `batch_identity.py`）

- [ ] 常规参考集已执行 `coverage.py`，版本口径（`document` vs `work`）与原始出处一致，无未决重复参考项（`potential_reference_duplicates`）。
- [ ] 逐批到达身份场景已执行 `batch_identity.py`，401/403/超时均记为 `unobserved`，早期批次快照未被覆盖，冲突撤销已记录。

## 5. 结果契约与诚实状态（`verify-result`）

- [ ] 已运行 `scripts/search_audit.py verify-result --result /app/output/result.json` 且退出码为 `0`。
- [ ] 顶层包含非空 `case_id`、`status`、`sources`、`uncertainties` 及题目 `output_contract` 要求的全部字段。
- [ ] 只要存在任意失败、超时、限流（429）或权限受限（401/403）的数据库/接口，`status` 必须为 `partial`（严禁报 `complete`）。
