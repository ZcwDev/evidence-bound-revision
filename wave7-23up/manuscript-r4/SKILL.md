---
name: source-grounded-manuscript
description: 从给定研究材料、数据表、图表和文献生成或修订可编辑学术文稿，严格保障 IMRaD 结构完整、跨章节数值与统计口径一致、引文与图表零错配、论断力度克制，并通过零依赖脚本完成机械复核与溯源交付。
---

# 循证学术论文写作与一致性核验

交付作者可直接编辑的真实文稿（而非提纲或写作建议），让正文、图表、引文与原始材料严丝合缝，不以冗长流程模板挤占正文质量与预算。

## 1. 解析任务边界与输入材料
1. 先读取 `/input/case.json`、`task.md`、`output_contract` 与 `environment/resources.yaml`，列出输入目录并阅读实际材料，绝不凭题目标签猜数据。
2. 明确动作类型（撰写/修订/校对/格式整理）、目标语言、受众、篇幅、模板与引用格式。局部写作或改稿严格遵守授权范围，逐字保留锁定段与原有格式，不擅自扩写成整篇 IMRaD。
3. 运行 `python3 scripts/manuscript_audit.py inventory-evidence --input-dir <input_dir> --output /app/work/evidence_inventory.json`，为所有输入文件建立相对 POSIX 路径、SHA-256 摘要及可核验数值/图表/文献索引。
4. 来源有优先级时从高优先级；同级材料实质冲突时显式记录冲突，不私自择一掩盖。PDF/图片优先用已有工具抽字或渲染看图，未读材料标明未读及影响。

## 2. 事实精度与科学克制
- **数值与统计口径**：保留独立样本量 `n`（不得用技术重复膨胀）、单位、分母、时间窗口与比较对象；`Mean ± SD`、`SE`、`95% CI` 与 `Median (IQR)` 严禁混用。
- **派生计算**：仅在原始数据足够时用 Python 实算并统一舍入；绝不心算或编造 `P` 值、效应量或显著性。
- **图表与原始数据**：核对实际图面坐标、误差棒定义、样本量与图注；明确区分原始表值与图面近似读数，不拿错列 PDF 抽字代替看图。
- **论断力度校准**：观察性/回顾性/队列研究严禁升级为因果论断；组内变化不得偷换为优于对照；不显著不得写成"证明无差异"；机制推测与未来计划须与已测事实区分。
- **引文与声明**：每条文内引用须与参考文献逐项对应且语义支撑该句；不编造 DOI/PMID，缺失 DOI 标"DOI 待核"，未外部核验不称已独立验证。缺失伦理审批号、资助、利益冲突或数据链接时标"待作者确认"，不编造批准号或"免除伦理"。

## 3. 组织高质量学术正文与可编辑产物
- **IMRaD 与局部稿件**：完整论文须覆盖 Title、Abstract、Introduction、Methods、Results、Discussion、Limitations 与 References；Abstract 的目的、方法、关键数值与结论必须与 Results 及表格完全一致；Methods 只写实测步骤；Discussion 明确区分发现、解释与真实局限。
- **学术文风**：每段遵循"清晰主题句 + 定量依据 + 适用边界"，去除空泛拔高、占位符（`TBD`/`[INSERT]`）与 AI 元话语，保留关键阴性结果；修订任务仅做有材料依据的改动并在 `change_log` 如实记录前后差异。
- **可编辑落盘与预览**：尽早在 `/app/output/` 落盘真实可编辑文件。需生成 `.docx` / `.tex` / PDF 预览时参阅 [artifacts.md](references/artifacts.md)，使用原生标题、段落、表格和公式，经 LibreOffice/Poppler 渲染 PDF/PNG 并逐页检查版面后再宣称预览完成。

## 4. 机械复核与契约交付
完成主稿后，执行零依赖一致性核对（局部章节任务加 `--mode section`；核查细则见 [audit-rubric.md](references/audit-rubric.md)）：

```bash
python3 scripts/manuscript_audit.py audit-manuscript \
  --manuscript /app/output/<manuscript.md> --evidence /app/work/evidence_inventory.json
```

仅针对报错项定向修正，并快速复核五项关键一致性：
- 摘要、正文、表格与图注的样本量、单位、方向、效应量、区间与显著性完全一致；
- 每条文内引用、Figure/Table 编号与参考文献及图表定义一一对应，无孤立或伪造条目；
- 论断力度与研究设计匹配，阴性结果、观测窗口与真实局限未遗漏；
- 授权外锁定文本与模板样式原样保留，无占位符或 AI 元话语残留；
- 伴随文件 `/app/output/audit_summary.json` 含相对 POSIX 路径与已验 SHA-256 的 `sources[]` 及结构化 `uncertainties[]`。

完成修正后执行整包校验：

```bash
python3 scripts/manuscript_audit.py verify-package \
  --manuscript /app/output/<manuscript.md> --audit-summary /app/output/audit_summary.json \
  --result /app/output/result.json --input-dir <input_dir> --case-id <case_id>
```

## 5. 按现场契约回交与诚实边界
- 原样保留 `case_id` 与现场 `output_contract` 的全部原有字段，不强塞外源 schema 破坏契约；`result.json` 须通过严格 JSON 校验（禁止 `NaN`/`Infinity`），所有声明的产物路径真实存在。
- 缺项、未读材料、工具受限与内容冲突分门别类写入 `uncertainties[]` 并如实标注运行状态，不将不完整交付伪装为完全通过。
- 本 Skill 零第三方依赖、不依赖个人文件或网络；不预制固定案例答案，不编造评测得分。
