---
name: reference-set-coverage
description: Audit literature retrieval coverage, deduplication, and missed records against a frozen independent reference set, explain omissions with line-level evidence, measure supplemental search gains, and verify final result integrity.
---

# 检索覆盖与遗漏复核

本 Skill 用于围绕“参考集构建—去重与冲突核查—覆盖率测量—漏检归因—定向补检—结果验收”完成可复算的科研检索审计，杜绝四类典型失效：以结果定义分母、将未命中当作不相关、归因泛泛、补检空转。

## 先选入口

先读 `/input/case.json`、`/input/task.md`、参考清单和日志的查询算法说明。若工单明确给出本地快照、已导入标记、字面量查询顺序，并要求交 result.json、coverage.csv、report.md、replay.py 四件，用下方一条命令先落盘参考身份和查询声明，再生成四件。把 `参考清单相对路径` 改为工单指定的路径，`/app/output` 初次应为空，只有授权全收才用 `--all-entries`。

```sh
mkdir -p /app/output && python3 /skills/weekly-skill/audit_snapshots.py /input/case.json '参考清单相对路径' /app/output --literal-local-log --all-entries
```

按 README 的离线条件核对来源、字段、年份、去重和指定的对照。工单授权时追加 `--compare-snapshot`、`--compare-source` 和 `--compare-fields`。范围、待核登记、校验清单和 ID 沿用首证选项。脚本返回后，从另一目录运行 `python3 /app/output/replay.py /input`，按原工单核对 JSON、CSV、逐条遗漏归因和补检效果。使用工单自己的 `output_contract`，保留原要求的字段名和状态。本地四件路径到此已完成脚本环节。若入口不适用或失败，保留已有阶段文件，按工单接续到首证或其他适用入口。已保存首证时，在独立空目录运行回放并复核后再接续交付。

## 先保全原始参考证据

上述四件入口不适用时，先用工单指定的独立参考清单落盘范围、身份与处置，再做查询和归因。支持 BibTeX、JSON、CSV、TSV。

```bash
mkdir -p /app/output && python3 /skills/weekly-skill/first_evidence.py /input/case.json '参考清单相对路径' /app/output --all-entries
```

`参考清单相对路径` 是题给先验清单相对于 `/input` 的路径。只有工单授权纳入原件所有条目时使用 `--all-entries`。仅纳入特定卷、期、年份或文献类型时，按原工单改用 `--where '字段=值一|值二,另一字段=值'`。重复 `--where` 为或，同一选项内以逗号连接的条件为且。BibTeX 的 `NUMBER` 按 `issue` 指定。仅按原工单需要追加 `--id-prefix`。材料明确要求一个待核登记而清单未列时，追加 `--expected-unresolved-from task.md`。有原件校验表时可加 `--manifest` 绑定该材料。已在清单里定位到指定的待核条目时，另用 `--unresolved-where '字段=值'` 绑定该行。完整工单允许 `partial` 时使用这个入口。

首次写入的 `result.json` 保留原件摘要与行或 JSON 指针、独立参考范围、确认的唯一 DOI 分母和待核处置。CSV/TSV 保留物理行区间、原行引文和标识出处；歧义 DOI 留待人工核查。明确指定的待核登记缺失或无法定位时，名义分母为未知。覆盖率为空，`query_replay_status` 为 `not_replayed`，`misses_status` 为 `not_assessed`。如需随首证保留 `case.json` 指定日志的查询式、来源、快照和原声明状态，可加 `--include-local-log-facts`。结果在 `local_log_facts` 中，所有实际计数仍为未知。给同题重试时保留原文件。继续执行真实查询、排序、遗漏定位、定向补检，并按以下流程补齐附件和字段后更新为终件。

## 1. 输入核对与参考集冻结

1. 先读实际 `/input/case.json`、`task.md`、指定材料与 `output_contract`，严禁依据领域标签猜造文献、全文或在线覆盖结论。
2. 采用题给参考集时保留版本、资格与逐条出处；需自建时从独立综述、指南或专家种子建立，在基线检索前冻结分母并留存原始定位。
3. 通用检索流程若需要整理记录，可运行 `scripts/search_audit.py dedup-records` 核对跨源标识和元数据。本地四件流程保留自己的逐查询原始行，重复行照原日志计入原始命中。遇到 `unresolved_identity_groups` 时，回查各行出处，把对应身份留待复核。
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

### 先保存已观察的阶段结果

冻结参考集并获得首个可核实的查询回执后，尽早保全已观察的查询和匹配，再撰写报告、做归因与补检。使用同一份 `coverage.py` 输入，在每个参考条目与查询上添加 `source_file`，指向 `/input` 下实际登记或回执的相对文件路径。保留原请求顺序、定位与返回行顺序。已观察零填空数组，未观察填 `null`，只将确实读到的返回行传入。

```bash
python3 /skills/weekly-skill/early_result.py /input/case.json /app/work/input.json /app/output
```

该命令只创建一次 `result.json`，需让工作与输出目录处于同一文件系统。它保存固定分母、实际查询及确认命中、未观测项和来源摘要，总状态始终为 `partial`。实际工单若不允许 `partial`，或尚无可核实查询回执，应直接按工单处理。续跑时读取原件并有意替换阶段结果，完成全部工单要求后照常通过下文门禁。阶段文件不能替代报告、逐条漏检归因、材料要求或最终复核。逐批身份审计仍走 B 的原入口。

## 3. 漏检归因与定向补检

1. 对每条基线漏检做行级反证，落实到具体查询式、检索字段、时间窗、来源收录或标识异常；证据仅能定位到故障层时标记 `undetermined`。
2. 按漏检类别设计定向补检（同义词扩展、字段放宽、时段修正、来源补充、引文追踪），逐轮记录新增命中与边际收益；重复命中不重复计分，已知目标定向补检单独列示。
3. 明确停止条件（预算耗尽、连续两轮零新增或残余遗漏已可解释）。

## 4. 覆盖完整性与交付门禁（`scripts/search_audit.py`）

通用检索计划和使用 `uncertainties` 的通用结果走下列校验（仅依赖 Python 3 标准库）。离线四件的记账字段与状态按自身契约及独立回放核对。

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
