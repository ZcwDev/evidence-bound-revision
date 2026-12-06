# Reference-Set Coverage & Retrieval Audit Skill (`r9-candidate`)

面向科研文献检索审计的 Agent Skill，支持在冻结独立参考集的前提下完成**标识归一化与去重、跨源冲突检测、覆盖率复算、逐批身份时序核验、行级漏检归因、定向补检评估与最终交付门禁校验**。

## 目录结构

```text
submission/
├── SKILL.md                  # Agent 调用指令与端到端审计流程
├── README.md                 # 本说明文档
├── coverage.py               # 常规参考集覆盖率、版本裁决(identity_reviews)与补检增量审计
├── batch_identity.py         # 逐批到达的命名空间文档键身份核验与历史快照审计
├── scripts/
│   └── search_audit.py       # 确定性去重、覆盖/泄漏/时序检查与 result.json 契约门禁（r9）
├── references/
│   └── scorecard.md          # 对齐评分维度与失效模式的交付前自查清单
└── example/                  # 合成最小调用示例（仅用于演示接口，非正式案例结果）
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
- 平台加载后路径通常位于 `/skills/weekly-skill/`。

## 核心脚本与 r9 增强

1. **`scripts/search_audit.py dedup-records`**：
   - 按规范化 DOI（支持 URL 百分号解码并剥离 `#fragment` 与查询参数）、PMID、arXiv ID（去 `vN`）及 `title + year` 去重。
   - 统一输出整型 `year`（`int | null`），保留完整 `provenance`，标记 `has_metadata_conflicts`、`metadata_conflicts` 与 `identifier_conflict_pairs`。
2. **`coverage.py` & `batch_identity.py`**：
   - 完整保留冻结参考集覆盖率、版本裁决（`document` / `work`）与逐批到达身份历史快照审计能力。
3. **`scripts/search_audit.py verify-coverage`**：
   - 核对必需查询/分面/纳排标准、零命中与失败/401/403 `unobserved` 披露、排除/撤稿/未核验记录泄漏、整型 `year`、冲突感知核验状态、1-based 证据指针（可选 `--base-dir`）及批次非回填约束。
4. **`scripts/search_audit.py verify-result`**：
   - 强制结构化 `uncertainties`（`{id, category, severity, affected_ids, description}` 对象数组）、整型 `year`、冲突感知 `verification_status`（禁止 `has_metadata_conflicts=true` 且 `verified=true`）、1-based 证据指针与降级强制 `partial` 状态。
