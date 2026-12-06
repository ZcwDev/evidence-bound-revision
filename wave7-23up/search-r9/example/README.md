# Minimal Synthetic Examples (Example Only)

> **NOTE / 声明**：本目录中的所有输入与示意数据均为**合成示例（EXAMPLE ONLY）**，仅用于展示本 Skill 各脚本的数据接口与完整调用流程，不代表任何正式评测案例或真实文献结果。

## 快速演练命令

在 `submission/` 根目录下运行：

```bash
# 1. 去重与跨源元数据冲突检查
python3 scripts/search_audit.py dedup-records --records example/sample_records.json

# 2. 计划覆盖与排除记录泄漏检查
python3 scripts/search_audit.py verify-coverage \
  --plan example/sample_plan.json \
  --results example/sample_results.json

# 3. 最终结果契约与诚实 partial 状态校验
python3 scripts/search_audit.py verify-result --result example/sample_result.json

# 4. 常规参考集覆盖率与版本裁决审计
python3 coverage.py example/sample_coverage_input.json /tmp/example_coverage_out.json

# 5. 逐批到达候选身份审计
python3 batch_identity.py example/sample_batch_input.json /tmp/example_batch_out.json
```

## 示意输出要点（Example Only）

- `dedup-records`：输入 3 条合成记录合并为 2 条规范记录，其中 `doi:10.1234/example-alpha` 合并了 Crossref 与 EuropePMC 两条记录，并标记出 `year`（2023 vs 2024）与 `venue` 元数据冲突。
- `verify-coverage`：`ok=true`，所有必需查询、分面和纳排标准均已覆盖，`zero_hit_queries` 如实报告 `Q2`，`failed_queries` 如实报告 `Q3`（429 限流），`leaked_records` 为空，`recommended_status="partial"`。
- `verify-result`：`ok=true`，因为存在 `Q3`（`http_status=429`）限流，`declared_status="partial"` 与 `enforced_status="partial"` 一致。
- `coverage.py`：基线命中 `1/2`，补检新增 `1` 条，合并 `2/2`。
- `batch_identity.py`：第一批 `0/1`（`A` 待核），第二批 `1/1` 确认并新增 `A`，且不改写第一批快照。
