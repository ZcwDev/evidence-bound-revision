---
name: bio-replicate-errorbars
description: 按 raw.csv 与 design.json 严格区分生物独立重复与技术重复，生成符合规范的生物实验统计图（figure.svg、600 dpi figure.png、英文 caption.txt 与 result.json）。
---

# 生物实验样本计数与误差线（S04）

## 第一步：读取真实任务契约与实验设计（禁止盲猜列名）
1. 先读取 `/input/task.md`、`/input/case.json`（含 `case_id` 与 `output_contract`），打印 `design.json` 全文与 `raw.csv` 表头及前 10 行。
2. 明确实验组别、独立生物个体标识（`n_bio`）、技术重复标识、配对关系（paired lines）、误差线类型（SD / SEM / 95% CI / IQR）、统计检验与线性/对数尺度要求。

## 第二步：适配并执行 `make_plot.py`
1. 以 `/skills/weekly-skill/make_plot.py` 为基线复制到 `/app/work/make_plot.py`（并同步保存最终版到 `/app/output/make_plot.py`，严格保持 CLI：`python3 make_plot.py <raw.csv> <design.json> <输出目录>`）。
2. 严格执行生物统计红线：
   - **禁止伪重复（pseudoreplication）**：必须先按「组别 + 独立生物个体」聚合技术重复，所有均值、误差线、`n` 计数和统计检验均基于独立生物个体数 `n_bio`；
   - **配对数据**须绘制个体连线（paired lines）；**对数尺度**须按 `design.json` 指定口径处理（不漏掉非正值校验）；
   - **可编辑矢量 + 600 dpi 位图**：`svg.fonttype = "none"`，PNG 严格以 **600 dpi** 导出，叠加个体散点避免柱状图遮蔽分布。
3. 运行：`python3 /app/work/make_plot.py <raw.csv> <design.json> /app/output`

## 第三步：核验全部必交产出
确认 `/app/output/` 下齐备且通过校验：
1. `figure.svg`（可编辑矢量文字）与 `figure.png`（实测 **600 dpi**）；
2. `caption.txt`（准确英文图注，写明独立生物重复数 `n`、技术重复聚合方式、误差线定义、尺度及配对/检验口径）；
3. `result.json`（含 `case_id`、`status`、`sources`、`uncertainties` 及 `output_contract` 全部字段）。
