---
name: xrd-figure-audit-fix
description: 依据 data.json 对约定双面板 XRD 图稿包（figure.svg、figure.png、data.json、tools/svg2png.py）编写并运行 fix_figure.py <图稿包目录> <输出目录>，精准修复全部真实缺陷并保留实验曲线原貌，输出 figure.svg、figure.png、issues.json 与 result.json。
---

# XRD 图稿自查与修复（XRD）

## 路径与执行原则（禁止硬编码路径）
- 严格以当前任务提示词给出的 `<图稿包目录>` 与 `<输出目录>` 为准，**绝不硬编码** `/input` 或 `/app/output`。
- 先完整列出 `<图稿包目录>` 下全部文件，打印 `data.json` 全文，并用 Python `xml.etree.ElementTree` 完整解析 `figure.svg` 的所有元素（`viewBox`、宽/高、所有 `<text>` 内容与坐标、所有 `<line>`/`<polyline>`/`<path>` 的坐标、颜色、线宽与分组 id/class）。

## 逐项全面核对 `figure.svg` 与 `data.json`（找全真问题、零误改）
逐一检查以下全部维度，把每项发现的真实缺陷记录下来，**严禁修改任何实验 XRD 曲线数据点或原本合规的元素**：
1. **坐标轴与辐射源标注**：横轴是否为 `2θ (°)` / `2θ (deg.)`（修复 `2theta`、缺单位等）、纵轴是否为 `Intensity (a.u.)`、辐射源标注（如 `Cu Kα`、`λ = 1.5406 Å`）是否与 `data.json` 一致、刻度范围与刻度数值是否与 `data.json` 及面板数据一致。
2. **样品名称、图例与顺序**：逐条核对每条曲线对应的样品名称拼写、上下标、颜色对应关系及上下堆叠顺序是否与 `data.json` 完全一致。
3. **衍射峰位与晶面指标 `(hkl)`**：核对每个峰位标注的 `2θ` 位置、晶面指标 `(hkl)`、是否错标/漏标/与曲线或其他文字重叠。
4. **标准卡片（PDF/JCPDS）参考面板**：核对标准卡片编号、物相名、参考竖线的 `2θ` 位置与相对强度是否与 `data.json` 一致。
5. **双面板布局与单/双栏尺寸**：核对 `viewBox`、物理尺寸（mm/in）、双面板对齐（上下两面板横轴 `2θ` 范围与像素映射对齐）、文字字号底线与边缘无裁切。

## 编写并运行 `fix_figure.py <图稿包目录> <输出目录>`
以本 Skill 同目录的 `fix_figure.py` 为起点，按本次 `figure.svg` 与 `data.json` 的真实 DOM 结构完善精准 XML 修复逻辑（保持原始实验曲线 `<path>`/`<polyline>` 坐标原封不动！），执行：
1. 生成修复后的 `<输出目录>/figure.svg`；
2. **务必调用图稿包自带的 `tools/svg2png.py`** 将 `<输出目录>/figure.svg` 同步导出为 `<输出目录>/figure.png`（保证矢量图与位图 100% 一致；运行前先检查 `tools/svg2png.py` 的参数用法）；
3. 生成 `<输出目录>/issues.json`（逐项列出元素标识、发现的具体问题、依据的 `data.json` 字段、实际修复动作与修复状态，做到与实际 SVG 改动 100% 一一对应）；
4. 生成 `<输出目录>/result.json`（含任务要求的全部契约字段、产出路径、修复汇总、来源文件与状态）。

## 执行后必做验证
运行 `python3 fix_figure.py <图稿包目录> <输出目录>` 后，用 Python 校验：实验曲线坐标与原 `figure.svg` 逐字一致；全部 `issues.json` 声称修复的项在输出 `figure.svg` 中均已真实生效；`figure.png` 由修复后 `figure.svg` 重新生成且非空；`issues.json` 与 `result.json` 均为合法 JSON。
