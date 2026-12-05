# Reference-Set Coverage & Retrieval Audit Skill (`r8-candidate`)

面向科研文献检索审计的 Agent Skill，支持在冻结独立参考集的前提下完成**去重与冲突检测、覆盖率复算、逐批身份核验、行级漏检归因、定向补检评估与最终交付门禁校验**。

## 目录结构

```text
submission/
├── SKILL.md                  # Agent 调用指令与端到端审计流程
├── README.md                 # 本说明文档
├── coverage.py               # 常规参考集覆盖率、版本裁决(identity_reviews)与补检增量审计
├── batch_identity.py         # 逐批到达的命名空间文档键身份核验与历史快照审计
├── scripts/
│   └── search_audit.py       # 确定性去重、计划覆盖/泄漏检查与 result.json 契约门禁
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
- 无需预先安装额外包；平台加载后路径通常位于 `/skills/weekly-skill/`。

## 脚本与调用方式

### 1. 去重与跨源元数据冲突检测（`scripts/search_audit.py dedup-records`）

```bash
python3 scripts/search_audit.py dedup-records \
  --records example/sample_records.json \
  --output /tmp/dedup_out.json
```
- 按规范化 DOI、PMID、arXiv ID（去版本号 `vN`）以及规范化 `title + year` 去重。
- 保留每条合并记录的完整来源溯源（`provenance`、`sources`、`raw_identifiers`）。
- 自动标记跨源元数据冲突（`year`、`author`、`venue` 不一致），并对同 `title + year` 但不同已知标识符的记录拒绝静默合并（输出 `identifier_conflict_pairs`）。

### 2. 参考集覆盖率与版本裁决（`coverage.py`）

```bash
python3 coverage.py example/sample_coverage_input.json /tmp/coverage_out.json
```
- 计算基线、补检与合并覆盖率、遗漏率、逐条命中状态与补检增量。
- 支持 `identity_reviews`（`scope=document` 与 `scope=work`）、参考集重名预警（`potential_reference_duplicates`）、跨窗口多 DOI 待定（`pending_identity`）及失败查询的诚实 `null` 口径。

### 3. 逐批候选身份审计（`batch_identity.py`）

```bash
python3 batch_identity.py example/sample_batch_input.json /tmp/batch_out.json
```
- 按批次到达顺序追踪命名空间文档键确认、待核项、401/403 `unobserved` 限制及冲突引发的确认撤销（`revoked_reference_ids`），同时保持早期快照不变。

### 4. 计划覆盖与排除记录泄漏门禁（`scripts/search_audit.py verify-coverage`）

```bash
python3 scripts/search_audit.py verify-coverage \
  --plan example/sample_plan.json \
  --results example/sample_results.json
```
- 校验 `required_queries`、`required_facets`、`inclusion_criteria`、`exclusion_criteria` 是否全部落实。
- 显式报告零命中查询（`zero_hit_queries`）和失败查询（`failed_queries`），禁止静默忽略。
- 检查最终综合集（`final_synthesis` / `included_records`）中是否存在被排除、撤稿或未核验记录泄漏（`leaked_records`）。
- 校验通过退出码为 `0`，存在缺口或泄漏退出码为 `1`。

### 5. 最终结果契约门禁（`scripts/search_audit.py verify-result`）

```bash
python3 scripts/search_audit.py verify-result \
  --result example/sample_result.json
```
- 校验 `case_id`、`status`、`sources`、`uncertainties` 完整性。
- 只要任何数据库/接口/查询出现失败、超时、限流（429）或 4xx/5xx 异常，强制 `status` 必须为 `partial`（若误报 `complete` 则返回退出码 `1` 并列出触发项）。

## 适用边界与失败处理

- **不替代全文阅读与正式系统综述纳排**：覆盖率仅在冻结参考集和已观测查询窗口内成立。
- **不外推在线全库**：离线或受限接口按实际留存响应与行号核查，缺观测时保留 `null` 与 `partial` 状态，不补造文献。
- **异常处置**：输入 JSON 缺失必填键、重复 ID 或违反状态/记录一致性（例如 HTTP 403 却记录为已观测）时，脚本直接返回非零退出码与明确错误信息，避免静默产出失真指标。
