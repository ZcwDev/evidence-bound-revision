---
name: fluorescence-microscopy-panel
description: 按输入目录中的 figure.json 与多页 16 位灰度 TIFF 及 OME-XML/JSON 元数据，编写并运行 make_figure.py <输入目录> <输出目录>，生成规范的荧光显微组图（figure.svg、figure.pdf、300 dpi figure.png、figure_info.json 与 result.json）。
---

# 荧光显微组图与比例尺（S03）

## 路径与执行原则（禁止硬编码路径）
- 严格以当前任务提示词给出的 `<输入目录>` 与 `<输出目录>` 为准，**绝不硬编码** `/input`、`/app/output` 或固定 Skill 路径。
- 先完整检查 `<输入目录>` 内所有文件：打印 `figure.json` 全文、列出所有 `.tif`/`.tiff` 文件、解析 OME-XML（`tifffile` 或 `PIL` 标签 `ImageDescription`）或同名 `.json` 元数据，确认真实键名、像素物理尺寸（`pixel_size_um`）、位深（16-bit）、通道顺序、目标伪彩/LUT、拼图行列结构、放大插图（ROI/inset）与比例尺长度（`scale_bar_um`）。

## 编写并运行 `make_figure.py <输入目录> <输出目录>`
以本 Skill 同目录的 `make_figure.py` 为起点（按实际 `<输入目录>` 的真实 JSON/OME-XML 结构现场完善，不套死默认字段名），确保脚本可独立通过 `python3 make_figure.py <输入目录> <输出目录>` 运行并满足以下全部硬指标：
1. **16 位原图无损读取与统一显示范围**：读取 16 位多页 TIFF 各通道原始像素值（严禁提前 8 位截断）；**同一通道在不同实验组/面板之间必须使用完全一致的显示范围 `[vmin, vmax]`**（若 `figure.json` 指定了显示范围则严格遵照，否则按该通道跨所有待对比组的全局分位数统一计算），并在 `figure_info.json` 如实记录每通道实际 `[vmin, vmax]`。
2. **色盲友好伪彩与 Merge 合成**：按配置映射各通道伪彩（默认优先色盲友好配色如蓝/绿/品红或青/黄/品红，避免红绿直接叠加），按线性加色合成 Merge 面板，保持各面板一致的对比度基准。
3. **精确物理比例尺**：严格按 `bar_px = scale_bar_um / pixel_size_um` 绘制白色比例尺并标注长度（如 `20 µm`）；若存在局部放大插图（inset），按实际裁剪放大倍率同步重算比例尺像素宽度并在原图画出对应 ROI 框。
4. **矢量文字与位图图像分离**：设置 `matplotlib.rcParams["svg.fonttype"] = "none"` 与 `pdf.fonttype = 42`，显微图像保留为高分辨率位图，面板编号（A/B/C…）、通道标题、组别名称与比例尺标注全部保留为可编辑 `<text>`，确保无文字重叠或边缘裁切。
5. **全量产物落盘与磁盘实测自检**：
   - `<输出目录>/figure.svg`（含嵌入位图与可编辑 `<text>`）
   - `<输出目录>/figure.pdf`
   - `<输出目录>/figure.png`（实测 **300 dpi**，`PIL.Image.open(...).info["dpi"]` 核验为 300）
   - `<输出目录>/figure_info.json`（真实记录每个面板的图像文件、像素宽高、位深、物理像素尺寸 `pixel_size_um`、通道显示范围、比例尺微米与像素长度）
   - `<输出目录>/result.json`（含任务要求的全部契约字段、真实产出路径、来源文件、状态与不确定性说明）

## 执行后必做验证
运行 `python3 make_figure.py <输入目录> <输出目录>` 后，用 Python 逐项检查 5 个文件全部非空、`figure.svg` 含 `<text>` 且无乱码、`figure.png` 实测 DPI = 300、`figure_info.json` 与 `result.json` 为合法 JSON 且数值与实际图像一致；若有任何偏差立即修正脚本并重跑。
