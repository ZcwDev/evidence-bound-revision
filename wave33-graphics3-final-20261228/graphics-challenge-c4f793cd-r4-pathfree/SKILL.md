---
name: bio-replicate-errorbars
description: 按 raw.csv 与 design.json 严格区分独立生物重复与技术重复，编写并运行 make_plot.py <raw.csv> <design.json> <输出目录>，生成规范的生物统计图（figure.svg、600 dpi figure.png、英文 caption.txt 与 result.json）。
---

# 生物实验样本计数与误差线（S04）

## 路径与执行原则（禁止硬编码路径）
- 严格以当前任务提示词给出的 `<raw.csv>`、`<design.json>` 与 `<输出目录>` 为准，**绝不硬编码** `/input` 或 `/app/output`。
- 先打印 `design.json` 全文与 `raw.csv` 表头、行数及前 15 行，确认真实列名与口径：实验组别列、测量值列、独立生物个体标识列（`bio_id` / `subject` / `animal`）、技术重复标识列、配对标识列（`pair_id`）、误差线类型（SD / SEM / 95% CI / IQR）、绘图形态、统计检验与线性/对数尺度要求。

## 编写并运行 `make_plot.py <raw.csv> <design.json> <输出目录>`
以本 Skill 同目录的 `make_plot.py` 为起点（按真实 `design.json` 与 `raw.csv` 键名现场完善，不套死默认列名），确保通过 `python3 make_plot.py <raw.csv> <design.json> <输出目录>` 运行并满足以下全部硬指标：
1. **严格杜绝伪重复（Pseudoreplication）**：先按「组别 + 独立生物个体」对技术重复求均值（或 `design.json` 指定的聚合函数），所有组均值、误差线、标注样本量 `n` 以及组间统计检验**必须且只能基于独立生物个体数 `n_bio`**，绝不把技术重复当独立样本计数。
2. **精确误差线与尺度处理**：严格按 `design.json` 指定的误差线口径（SD 使用无偏 `ddof=1`，SEM = `SD / sqrt(n_bio)`，95% CI 使用 t 分布临界值 `t_{0.975, n-1} * SEM`，IQR 使用 Q25–Q75）；若为对数尺度（`log10` / `log2`），按配置说明处理对数变换与非正值校验；若为配对设计，必须绘制同一生物个体跨组的配对连线（paired lines）。
3. **个体数据透明展示**：叠加所有独立生物个体的散点（可轻度水平抖动避免重叠），不得仅画无散点的裸柱状图掩盖数据分布；横轴或图注清晰标出每组真实 `n`。
4. **出版级矢量 + 600 dpi 位图**：设置 `svg.fonttype = "none"`，确保 `figure.svg` 中文字全部可编辑、无重叠裁切；`figure.png` 严格以 **600 dpi** 导出并实测核验 DPI。
5. **全量产物落盘与实测自检**：
   - `<输出目录>/figure.svg`（可编辑矢量统计图）
   - `<输出目录>/figure.png`（实测 **600 dpi** 位图）
   - `<输出目录>/caption.txt`（规范英文图注，准确写明独立生物重复数 `n`、技术重复如何聚合、中心量与误差线定义、线性/对数尺度、配对/统计检验口径）
   - `<输出目录>/result.json`（含任务要求的全部契约字段、各组实测统计量 `n_bio`/mean/SD/SEM、来源文件、状态与不确定性）

## 执行后必做验证
运行 `python3 make_plot.py <raw.csv> <design.json> <输出目录>` 后，用 Python 核验 4 个文件全部非空、`figure.png` 实测 DPI = 600、`caption.txt` 中每组 `n` 与实际独立生物个体数 100% 一致、`result.json` 合法且数值与图一致；若有偏差立即修正重跑。
