---
name: manuscript-methods-audit
description: Audit scientific design, variables, statistical methods, denominators, and reported effects with verified source anchors, deterministic peer-review consistency gates, and revision-ready findings.
---

# 研究方法与统计审查（Manuscript Methods & Statistics Audit）

以 `/input/case.json`、题给 `task.md`、原稿与附录为唯一事实依据，不依据领域标签补造数据或实验结果。先读取 `case_id` 与 `output_contract`，逐字记录字段名与层级：最终 `result.json` 必须原样保留 `output_contract` 全部顶层字段（不改名、不删减、不新增），仅填充值。清点原稿版本、可读页面、附录、补充材料与原始数据/代码可用性；工作文件写入 `/app/work`，最终交付与 `result.json` 写入 `/app/output`。PDF 优先 `pdftotext -layout` 逐页提取带换页符 UTF-8 文本，必要时渲染核对公式、表格与受影响页码；合并提取与检查以节省调用预算，每完成一个检查面即保存诚实的阶段性结果。

## 1. 覆盖轴与判定轴（先建账，再逐条判定）

- **覆盖轴**：题集六类审查面逐面给出结论——事实核验、引用支持、方法设计、统计报告、论证链、学术规范；任一面无证据即记 `unchecked` 并写明原因，不得留空。
- **判定轴**：每条问题必含状态（`passed` / `issue` / `needs_review` / `unchecked`）、信号类型（`factual_error` / `insufficient_evidence` / `reporting_norm` / `suggestion`）、严重度（`critical` / `major` / `minor` / `suggestion`）、精确原文定位、逐字摘录、判断依据、结论影响与可操作修改建议。
- **严重度校准**：已明示且实为错误→`factual_error`，按性质定 `critical|major|minor`；作者未报告或缺依据→`insufficient_evidence`，除报告规范强制项外不得判 major（探索性/描述性研究缺事后功效分析、非注册研究缺注册号均不构成硬伤）；可接受做法不得判硬伤，最多 `suggestion`；四舍五入贴近临界或信息不足→`needs_review`；语言润色与投稿决策不属本课范围。
- **反编造**：不得引用未逐字存在的句子、表号、章节或未报告的实验结果；每条判断必须同时给出可被第三方按记录独立重跑得到的定位与依据。

## 2. 五维巡检流程

1. **研究设计桥接表**：建立“研究问题/假设 → 设计类型 → 观测与分配/抽样单位 → 变量与分析集 → 估计量/模型 → 结论与外推”对照；先记录可通过项与无证据项，再列缺陷；明确配对、聚类与重复测量在主分析中的处理。
2. **分母路径与样本量**：为每项主要结果追踪招募、排除、随访、测量、分析、时间窗与缺失分母，区分人/样本/运行次数、单位与编码；核对样本量估算的效应量来源、方差/事件率、α、把握度与设计参数，并对照实际入组量、失访与剔除。
3. **变量定义与统计方法匹配**：核对暴露、结局、协变量与切点是否前后一致，模型依赖、参考水平、分布与残差假设、缺失机制、敏感性分析及多重比较是否与设计匹配；严格区分“未报告（证据不足）”“已明示且有误（事实/方法错误）”与“意图不明（待复核）”；关联结论不得充当因果识别。
4. **跨区核对与独立复算**：跨摘要、方法、结果、正文、表、图核对效应量、置信区间、精确 $p$ 值、统计量、自由度与百分比分母；在同一估计量、对比、置信水平与双侧口径下检验 CI 与显著性；利用原文原始数字至少完成一项有意义的独立复算，保存算式、输入、定位与结果，并写回对应条目。
5. **结构化定级与平衡审查**：按第 1 节判定轴输出全部条目，覆盖优势（`strengths`）、局限（`limitations`）与伦理/可复现性检查（`ethics_reproducibility`）；总体建议（`accept` / `minor_revision` / `major_revision` / `reject`）须与已验证缺陷的数量和严重度相称，分级规则见 `references/scorecard.md`。

## 3. 确定性审计工具（Python 3.9+ 标准库）

### 3.1 原文锚点索引与引文校验（`anchors.py`）
对 JATS XML 或带换页符 `\f` 的 UTF-8 文本建立稳定索引，防止数字或词元被截断匹配：
```bash
python3 /skills/weekly-skill/anchors.py index /app/work/manuscript.txt /app/work/anchors.json
python3 /skills/weekly-skill/anchors.py verify /app/work/anchors.json /app/work/claims.json /app/output/evidence-check.json
```
- 支持 JATS 摘要（`abstract:N/...`）、正文层级（`sec/p:N`）、表格行（`table/tbody/row:N`）与分页行范围（`page:P/line:A-B`，最多 30 个连续非空行）。
- 匹配仅折叠空白且校验词元边界；找不到或跨边界截断的摘录不得标为已验证。匹配只确认文字存在，科学判断须结合上下文、表头与列注独立完成。

### 3.2 审稿质量、一致性与交付契约门禁（`scripts/review_audit.py`）
输出最终 `result.json` 前依次执行三项确定性检查：
```bash
# 1. 核验每条 major/minor 问题的精确原文定位、逐字摘录、证据支撑与可操作修改建议（拦截编造引文/编造实验结果）
python3 /skills/weekly-skill/scripts/review_audit.py verify-issues \
  --review /app/work/review.json --manuscript /app/work/manuscript.txt \
  --output /app/output/issues-audit.json
# 2. 核验总体建议与已验证缺陷数量/严重度的一致性，并确认 strengths、limitations 与 ethics_reproducibility 均已覆盖
python3 /skills/weekly-skill/scripts/review_audit.py check-consistency \
  --review /app/work/review.json --output /app/output/consistency-audit.json
# 3. 核验结果字段、状态与来源；附录/补充材料/原始数据/代码不可获取时强制 status=partial 并记录 uncertainties
python3 /skills/weekly-skill/scripts/review_audit.py verify-result \
  --result /app/output/result.json --output /app/output/result-audit.json
```

## 4. 异常处理与交付边界

- 缺页、扫描件 OCR 低质量、图表无法解析、统计输出缺失、语言混杂或补充材料/原始数据/代码缺失时，如实记录受影响范围与所需材料，将相关条目置 `needs_review`/`unchecked`，并把结果标为 `partial` 与 `uncertainties`，绝不凭空补齐结论。
- 尽早保存诚实的阶段性 `/app/output/result.json`（保留原 `output_contract` 顶层字段与 `case_id`）并逐步完善；结果状态只用 `passed` / `issue` / `needs_review` / `unchecked`，未检查项须逐条列出并说明所需材料。
- 本 Skill 不负责文献检索与综述、全文翻译、语言润色或代写投稿决策。最小调用接口与格式示例见 `example/` 与 `README.md`。
