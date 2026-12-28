---
name: battery-cycling-plot
description: 按电池测试 CSV 与作图要求 JSON 规范计算比容量、容量保持率与库仑效率，生成出版级 figure.svg（可选 figure.png）与 result.json，严禁编造缺失循环数据或擅改口径。
---

# 电池充放电与循环性能作图（S05）

## 第一步：读取真实任务契约与数据列结构（禁止盲猜列名/单位）
1. 先读取 `/input/task.md`、`/input/case.json`（含 `case_id` 与 `output_contract`），打印 `<要求.json>` 全文与 `<数据.csv>` 表头及首尾若干行。
2. 逐项核对配置：活性物质量及单位（如 mg→g 换算）、容量记录方式（绝对容量 mAh/Ah 还是已归一化比容量 mAh/g）、目标循环号、保持率基准循环（如第 1 圈还是第 2 圈/活化后）、库仑效率定义（`Q_discharge / Q_charge * 100%` 或指定公式）与目标图宽（mm）。

## 第二步：适配并执行 `plot_cycles.py`
1. 以 `/skills/weekly-skill/plot_cycles.py` 为基线复制到 `/app/work/plot_cycles.py`（并同步保存最终版到 `/app/output/plot_cycles.py`，严格保持 CLI：`python3 plot_cycles.py <数据.csv> <要求.json> <输出目录>`）。
2. 根据真实 CSV 列名变体与配置要求适配脚本：
   - 严格按配置口径计算比容量、保持率与库仑效率，**严禁擅改口径**；
   - 遇局部循环数据缺失或 NaN 时**如实留空/断线并在 `uncertainties` 说明，严禁插值补造测量值**；
   - 双纵轴（比容量 + 库仑效率）配色清晰、单位规范（如 `mAh g⁻¹`、`%`）、图宽严格匹配目标 `width_mm`，设置 `svg.fonttype = "none"` 保留可编辑文字。
3. 运行：`python3 /app/work/plot_cycles.py <数据.csv> <要求.json> /app/output`

## 第三步：核验全部必交产出
确认 `/app/output/` 下齐备：
1. `figure.svg`（可读、图文完整、数值与配置口径 100% 对得上）及可选 `figure.png`；
2. `result.json`（含 `case_id`、`status`、实测关键电化学指标、`sources`、`uncertainties` 及 `output_contract` 全部字段）。
