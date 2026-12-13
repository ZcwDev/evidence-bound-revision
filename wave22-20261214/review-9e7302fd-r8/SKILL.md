---
name: manuscript-methods-audit
description: Audit scientific design, variables, statistical methods, denominators, and reported effects with verified source anchors, deterministic peer-review consistency gates, and revision-ready findings.
---

# 研究方法与统计审查（Manuscript Methods & Statistics Audit）

以 `/input/case.json`、题给 `task.md`、原稿与附录为唯一事实依据，不依据领域标签补造数据或实验结果。先读取 `case_id` 与 `output_contract`，清点原稿版本、可读页面、附录、补充材料与原始数据/代码可用性；工作文件写入 `/app/work`，最终交付与 `result.json` 写入 `/app/output`。PDF 优先使用 `pdftotext -layout` 逐页提取带换页符 UTF-8 文本，必要时渲染核对公式、表格与受影响页码。

## 1. 五维巡检流程

1. **研究设计桥接表**：建立“研究问题/假设 → 设计类型 → 观测与分配/抽样单位 → 变量与分析集 → 估计量/模型 → 结论与外推”对照；先记录可通过项与无证据项，再列缺陷。明确配对、聚类和重复测量在主分析中的处理。
2. **分母路径与样本量**：为每项主要结果追踪招募、排除、随访、测量、分析、时间窗与缺失分母，区分人/样本/运行次数、单位与编码。核对样本量估算的效应量来源、方差/事件率、$\alpha$、把握度与设计参数；探索性或描述性研究不得因缺少事后功效分析而判缺陷。
3. **变量定义与统计方法匹配**：核对暴露、结局、协变量与切点是否前后一致，模型依赖、参考水平、分布与残差假设、缺失机制、敏感性分析及多重比较是否与设计匹配。严格区分“作者未报告（证据不足）”“已明示且有误（事实/方法错误）”与“意图不明（待复核）”；关联结论不得充当因果识别。
4. **跨区核对与独立复算**：跨摘要、方法、结果、正文、表、图核对效应量、置信区间、精确 $p$ 值、统计量、自由度与百分比分母。在同一估计量、对比、置信水平与双侧口径下检验 CI 与显著性；四舍五入贴近边界时标为待复核。利用原文原始数字至少完成一项有意义的独立复算，保存算式、输入、定位与结果，并将结论写回对应审查条目。逐项复算并留存算式与容差：样本量（效应量/方差/事件率/$\alpha$/把握度/失访膨胀）、检验效能、实际入组→排除→随访→分析的分母链、多重比较校正前后 $\alpha$ 与 p 值、由效应量与标准误/df 反推的 CI 与检验统计量；偏差在舍入容差内判一致，越界则列 `needs_review` 并附反推数值。
5. **结构化定级与平衡审查**：按题给审查面输出，每条问题包含精确原文定位、信号类型（`factual_error` / `insufficient_evidence` / `reporting_norm` / `suggestion`）、状态（`passed` / `issue` / `needs_review` / `unchecked`）、严重度（`critical` / `major` / `minor` / `suggestion`）、原文摘录、判断依据、结论影响与可操作修改建议（禁止编造未报告实验结果）。同时覆盖优势（`strengths`）、局限（`limitations`）与伦理/可复现性检查（`ethics_reproducibility`），严重度与总体建议分级规则见 `references/scorecard.md`。修改建议按 `critical`>`major`>`minor`>`suggestion` 排序并编号，每条写成“位置→改法（具体统计量/表图补什么）→复算或复核方式”三步，不写“建议补充说明”式空话。

## 2. 确定性审计工具（Python 3.9+ 标准库）

### 2.1 原文锚点索引与引文校验（`anchors.py`）
对 JATS XML 或带换页符 `\f` 的 UTF-8 文本建立稳定索引，防止数字或词元被截断匹配：
```bash
python3 /skills/weekly-skill/anchors.py index /app/work/manuscript.txt /app/work/anchors.json
python3 /skills/weekly-skill/anchors.py verify /app/work/anchors.json /app/work/claims.json /app/output/evidence-check.json
```
- 支持 JATS 摘要（`abstract:N/...`）、正文层级（`sec/p:N`）、表格行（`table/tbody/row:N`）与分页行范围（`page:P/line:A-B`，最多 30 个连续非空行）。
- 匹配仅折叠空白且校验词元边界；找不到或跨边界截断的摘录不得标为已验证。匹配仅确认文字存在，科学判断须结合上下文、表头与列注独立完成。

### 2.2 审稿质量、一致性与交付契约门禁（`scripts/review_audit.py`）
在输出最终 `result.json` 前，依次执行三项确定性检查：
```bash
# 1. 核验每条 major/minor 问题的精确原文定位、逐字摘录、证据支撑与可操作修改建议（拦截编造引文/编造实验结果）
python3 /skills/weekly-skill/scripts/review_audit.py verify-issues \
  --review /app/work/review.json --manuscript /app/work/manuscript.txt \
  --output /app/output/issues-audit.json

# 2. 核验总体建议（accept/minor_revision/major_revision/reject）与已验证缺陷数量/严重度的一致性，
#    并确认 strengths、limitations 与 ethics_reproducibility 均已覆盖
python3 /skills/weekly-skill/scripts/review_audit.py check-consistency \
  --review /app/work/review.json --output /app/output/consistency-audit.json

# 3. 核验最终 result.json 的 case_id、status、sources、uncertainties；
#    若附录/补充材料/原始数据/代码不可获取，强制要求 status 为 partial 且记录不确定性
python3 /skills/weekly-skill/scripts/review_audit.py verify-result \
  --result /app/output/result.json --output /app/output/result-audit.json
```

## 3. 异常处理与交付边界

- 缺页、扫描件 OCR 低质量、图表无法解析或补充材料/原始数据/代码缺失时，如实记录受影响范围与所需材料，标记 `partial` 与 `uncertainties`，绝不凭空补齐结论。
- 尽早保存诚实的阶段性 `/app/output/result.json`（保留原 `output_contract` 顶层字段与 `case_id`）并逐步完善。
- 本 Skill 不负责文献检索与综述、全文翻译、语言润色或代写投稿决策。最小调用接口与格式示例见 `example/` 与 `README.md`。
