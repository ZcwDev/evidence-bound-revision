---
name: fluorescence-microscopy-panel
description: 按 figure.json 与 16 位多页 TIFF/OME-XML 元数据生成规范的荧光显微组图（figure.svg、figure.pdf、300 dpi figure.png、figure_info.json 与 result.json），严格校准物理比例尺、同步通道显示范围与可编辑文字。
---

# 荧光显微组图与比例尺（S03）

## 第一步：读取真实任务契约与输入元数据（禁止盲猜字段名）
1. 先读取 `/input/task.md`、`/input/case.json`（含 `case_id` 与 `output_contract`），列出 `/input/` 下全部文件（`figure.json`、TIFF 图像、OME-XML 或同名 JSON 元数据）。
2. 打印 `figure.json` 与元数据文件实际键名：确认通道名称/伪彩映射（色盲友好 LUT）、同通道跨组统一显示范围（`min`/`max` 或百分位）、物理像素尺寸（`pixel_size_um`）、比例尺长度（`scale_bar_um`）、局部放大插图（inset/ROI）及拼图网格布局。

## 第二步：适配并执行 `make_figure.py`
1. 以 `/skills/weekly-skill/make_figure.py` 为基线复制到 `/app/work/make_figure.py`（并同步保存最终可复用版到 `/app/output/make_figure.py`，严格保持 CLI：`python3 make_figure.py <输入目录> <输出目录>`）。
2. 根据 `/input/figure.json` 与 OME-XML/JSON 的真实字段结构适配脚本：
   - **同通道跨组严格统一显示范围**（绝不按单图各自自动拉伸导致对比失真）；
   - **精确物理比例尺**：`bar_px = scale_bar_um / pixel_size_um`（若有放大插图，按实际放大倍率重算比例尺）；
   - **位图与可编辑文字分离**：`svg.fonttype = "none"`、`pdf.fonttype = 42`，显微图像保留位图、面板标签/通道名/比例尺字样保留为可编辑 `<text>`。
3. 运行：`python3 /app/work/make_figure.py <输入目录> /app/output`

## 第三步：核验全部必交产出
确认 `/app/output/` 下齐备且真实有效：
1. `figure.svg`（含位图与可编辑 `<text>`）与 `figure.pdf`；
2. `figure.png`（实测 **300 dpi**、无文字裁切或重叠）；
3. `figure_info.json`（真实记录每面板像素尺寸、位深、物理像素尺寸、比例尺像素长度与统一显示范围）；
4. `result.json`（含 `case_id`、`status`、`sources`、`uncertainties` 及 `output_contract` 全部字段）。
