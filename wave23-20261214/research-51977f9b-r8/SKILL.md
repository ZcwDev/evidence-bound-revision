---
name: reproducible-systematic-review
description: Screen a fixed scientific literature corpus, freeze source intake hashes, reconcile record/report/study counts, evaluate evidence, and verify source-located bounded synthesis claims.
---

# 系统性文献综述（可复核流程 r4）

先读取 `/input/case.json` 与 `task.md` 的实际研究问题、材料目录、`case_id` 和 `output_contract`，再检查题给全文、题录与附件。只综述实际可读输入；不依据错误标签或公开示例推断正式内容。工作文件放 `/app/work`，最终产物、审计记录与 `result.json` 放 `/app/output`。遵循预算保护：尽早落盘可用阶段产物，验证命令每步最多运行 2 次（初检 + 最多 1 次修复重检），绝不因脚本重试阻塞交付；若仍失败，据实写入 `uncertainty` 与运行状态。

## 执行流程

1. **锁定检索与纳排协议。** 将研究问题拆解为对象、暴露/干预、对照、结局与研究设计。记录固定语料或数据库、可用字段、同义词、布尔检索式、时间与语言限制、运行日期及限制。固定语料包下实际筛查的是给定语料；候补外部检索式标为 `proposed`，未执行不报命中数。制定条款化、可判定的 I/E 编号与冲突优先级；任何中途偏离单列记录并标注受影响条目。
2. **一步冻结来源登记（`intake`）。** 在任何筛查判断前，用 `reconcile.py intake` 自动扫描实际语料目录并生成冻结登记表与 SHA-256 摘要，免去手工拼 JSON 与逐个计算哈希。区分 `record`、`report` 与独立 `study`：同一研究的会议摘要、预印本与全文共享同一 `study_id`，不得重复计入独立研究数。规范化后完全相同的明确 DOI 才自动判重；仅标题相似或版本关系须人工复核并写明理由。若换用新版本，保留原登记表并另记重登理由。
3. **逐条两轮筛查与计数对账。** 题录级状态为 `include`/`exclude`/`unclear`，仅明确不合格者在首轮排除；其余进入全文级评估（`include`/`exclude`/`unavailable`/`unclear`）。每条排除、不可得或不确定均须给出条款编号、具体理由与定位依据；纳入条须给 `source_locator` 与 `study_id`。逐篇阅读实际全文核对设计、条件与数值，全文不可得标 `unavailable` 并保留在流程与局限中。随后运行 `reconcile.py` 校验 PRISMA 计数守恒、DOI/去重逻辑与登记哈希绑定。
4. **逐项证据提取与质量评价。** 对纳入研究提取对象/材料、设计、对照、干预/暴露、结局、量纲、条件、数值与不确定度（缺失即记缺失），每项附章节/页码/表行定位与来源标识。元数据与资助信息严格按单篇 source/report 隔离记录，不跨同研究其他报道继承，冲突字段并列保留原值。按实际研究设计选用恰当质量评价量表，逐维给出判断、原文依据与总体等级，并说明该等级如何影响综合权重。原文报告值与本次换算值分开标注；摘要不能替代全文限定。
5. **有界综合与论断回链验证（`claims`）。** 按核心问题汇总支持证据、冲突证据、研究空白与无法确定项，严格区分材料事实、合理推断与待查空白。仅在比较条件一致时谨慎汇总且避免把同一研究的多篇报道当作独立研究重复计数。将综合论断写入 `/app/work/claims.json`，运行 `reconcile.py claims` 自动校验每条论断至少映射 1 个已纳入 `study_id` 且具备非空 `source_locator`、拒绝引用 `excluded`/`unavailable`/`unclear` 记录，并拦截同 `study_id` 多报道重复计数。固定语料任务下结论限于该语料范围，不宣称全球全面性或已完成新实验。
**证据确定性与异质性。** 对每条综合结论按 GRADE 五域（偏倚风险、不一致性、间接性、不精确性、发表偏倚）给出高/中/低/极低确定性等级与降级理由，并报告异质性（I²/τ² 或定性不一致）及排除高偏倚研究或换模型的敏感性分析；结果写入 `claims.json` 的 `certainty` 与 `heterogeneity` 字段。

## 三步验证命令（零外部依赖，Python 3.9+ 标准库）

每步最多运行 **2 次**（首次运行 + 发现字段错误时修复后重跑 1 次），不陷入循环重试；若需重跑且输出文件已存在，换用新文件名（如 `-v2.json`）以保留审计轨迹。

```bash
# 1) 筛查前冻结语料清单并获取 registry_sha256（输出位于 source-root 之外）
python3 /skills/weekly-skill/reconcile.py intake \
  --source-root /input/corpus \
  --out /app/work/intake.json \
  --version 2026-12

# 2) 筛查后对账 PRISMA 计数与来源哈希绑定（填入上一步输出的 registry_sha256）
python3 /skills/weekly-skill/reconcile.py /app/work/screening.json /app/output/screening-counts.json \
  --source-root /input/corpus \
  --registry /app/work/intake.json \
  --registry-sha256 "$INTAKE_SHA256"

# 3) 综合后验证论断回链与研究级防重复计数
python3 /skills/weekly-skill/reconcile.py claims \
  --screening /app/work/screening.json \
  --claims /app/work/claims.json \
  --out /app/output/claims-audit.json
```

### 关键输入格式（极简示意，勿直接照搬至正式案例）

- **筛查表 `screening.json`**：数组，每项含 `id`、`title_state`、`fulltext_state`、`source_id`、`version`；纳入项必填 `source_locator` 与 `study_id`；排除/不可得/不确定项必填非空 `reason`；重复项填 `duplicate_of` 并留空筛查状态。无可读全文时冻结登记表为 `{}`，逐条如实标 `unavailable`。
- **论断表 `claims.json`**：数组，每项含 `claim_id`、`statement`、`evidence`（非空数组，每条含 `study_id`、`record_id`（建议）、非空 `source_locator`）；可选 `reported_study_count`。若同一论断引用同一 `study_id` 下多篇报道且未显式声明合并（`allow_multi_report_same_study: true` 且 `reported_study_count` 不超独立研究数），工具直接报错拦截。

## 最终交付与自检

按 `output_contract` 在 `/app/output/result.json` 组装结构化结果，保留 `case_id`、诚实运行状态、主结论、证据矩阵、不确定性/局限与变更记录，并链接真实生成的筛查表、计数对账与论断校验产物。推理保持精简，优先保证完整有效 JSON、PRISMA 计数与检索式原文不被截断。完整说明、评分对照与最小可运行示例见 `README.md`、`references/scorecard.md` 与 `example/`。
输出前用 `python3 -m json.tool /app/output/result.json` 或等价方式本地解析，确保 JSON 完整未截断；接近预算时先落盘主结果、PRISMA 计数与检索式原文，再补细节。
