---
name: xrd-figure-audit-fix
description: 依据 data.json 对约定双面板 XRD 图稿（figure.svg / figure.png）做全面自查与精准修复，保留实验曲线原貌，通过 tools/svg2png.py 同步导出 figure.png 并输出 issues.json 与 result.json。
---

# XRD 图稿自查与修复（XRD）

## 第一步：全面读取图稿包与 `data.json` 事实基准
1. 先读取 `/input/task.md`、`/input/case.json`（含 `case_id` 与 `output_contract`），列出图稿包目录下全部文件（`figure.svg`、`figure.png`、`data.json`、`tools/svg2png.py`）。
2. 解析 `data.json` 全部字段（样品名称/顺序、衍射峰位 2θ、晶面指标 hkl、标准卡片 PDF 编号与峰位、坐标轴范围与刻度、单/双栏版面尺寸要求），并完整解析 `figure.svg` 的 XML DOM（所有 `<text>`、`<line>`、`<path>`、`<polyline>`、`viewBox`）。

## 第二步：逐项审计并适配 `fix_figure.py`
1. 以 `/skills/weekly-skill/fix_figure.py` 为基线复制到 `/app/work/fix_figure.py`（并同步保存最终版到 `/app/output/fix_figure.py`，严格保持 CLI：`python3 fix_figure.py <图稿包目录> <输出目录>`）。
2. 将 `figure.svg` 与 `data.json` 逐项比对，找出并修复所有真实缺陷（不误报、不误改合规元素）：
   - 坐标轴标题/单位/符号（如 `2θ (deg.)` / `2θ (°)`、`Intensity (a.u.)`、`Cu Kα`）、刻度范围与刻度值；
   - 样品名称拼写/顺序/图例与 `data.json` 一致性、晶面指标 `(hkl)` 与峰位标注错位或重叠、标准卡片编号与参考竖线对齐；
   - **绝对红线**：严禁修改任何实验 XRD 曲线数据点或原本正确的数据位置！
3. 运行：`python3 /app/work/fix_figure.py <图稿包目录> /app/output`，并务必通过图稿包自带的 `tools/svg2png.py` 将修复后的 `figure.svg` 重新导出为 `figure.png`，保证矢量图与位图 100% 一致。

## 第三步：核验全部必交产出
确认 `/app/output/` 下齐备且互洽：
1. `figure.svg`（仅修复真实缺陷，实验曲线原封不动）；
2. `figure.png`（由修复后 `figure.svg` 经 `tools/svg2png.py` 同步生成）；
3. `issues.json`（逐项记录元素、问题描述、修复动作与状态，与实际改动 100% 一致）；
4. `result.json`（含 `case_id`、`status`、`sources`、`uncertainties` 及 `output_contract` 全部字段）。
