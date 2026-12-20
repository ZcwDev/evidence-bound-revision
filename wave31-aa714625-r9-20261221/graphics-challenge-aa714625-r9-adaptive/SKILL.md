---
name: artwork-export-preflight
description: 按期刊与出版技术规范导出科研图稿（TIFF/PDF/EPS），对真实生成文件逐项实测预检并输出 preflight.json、result.json 与可复用 export_artwork.py。当输入包含技术要求 JSON 与提供 make_figure() 的作图脚本时使用。
---

# 规范导出与文件检查（S06）

## 第一步：读取真实任务契约与输入结构（禁止盲猜字段名）
1. 先读取 `/input/task.md`、`/input/case.json`（含 `case_id` 与 `output_contract`）并列出 `/input/` 下全部文件。
2. 直接打印并检查输入中的 `<要求.json>` 与 `<作图脚本.py>` 实际内容：确认真实键名（如 `file_name`、格式、物理尺寸 mm/in、DPI、颜色空间、压缩、字体、透明度、线宽、大小上限）以及 `task.md` 对 `preflight.json` 与 `result.json` 的具体字段要求。

## 第二步：适配并执行 `export_artwork.py`
1. 以 `/skills/weekly-skill/export_artwork.py` 为基线复制到 `/app/work/export_artwork.py`（若任务要求交付可执行脚本或评测会复跑脚本，同时在 `/app/output/export_artwork.py` 保留最终适配版，严格保持调用接口：`python3 export_artwork.py <要求.json> <作图脚本.py> <输出目录>`）。
2. 若 `<要求.json>` 中存在嵌套键或额外要求项（如 `color_space`、`line_width_min_pt`、`embed_fonts`、`flatten_transparency`、`cmyk`、`compression`、`page_size_mm` 等），先在 `export_artwork.py` 中补齐对应解析、导出控制与实测预检逻辑，确保通用可复跑（不得硬编码单题答案）。
3. 执行导出与实测预检：
   ```bash
   python3 /app/work/export_artwork.py <要求.json> <作图脚本.py> /app/output
   ```

## 第三步：出版级导出与实测预检红线
- **精确物理尺寸**：严格使用 `fig.set_size_inches(width_mm / 25.4, height_mm / 25.4)` + `tight_layout()` 控制画布，**禁止**使用 `bbox_inches="tight"` 破坏目标物理尺寸（误差须在容差内）。
- **矢量与字体属性**：PDF/EPS 强制 `pdf.fonttype = 42`、`ps.fonttype = 42`（TrueType 嵌入，禁止 Type3 位图字体）；若要求禁止透明或目标为 EPS/CMYK，必须做实底展平（白色背景 + `alpha = 1.0`）。
- **TIFF 属性**：使用 Pillow 严格写出目标 `dpi=(dpi, dpi)`、`mode`（RGB/CMYK/L）与 `compression`（`tiff_lzw` / `tiff_adobe_deflate` / `raw` / `packbits`），严禁仅改头信息或插值造假。
- **线宽与字号底线**：若要求最小线宽或最小字号，导出前统一抬升所有曲线、坐标轴 spine、图例与文本；检查边缘无文字裁切、符号完整。
- **真实磁盘实测 `preflight.json`**：每项指标必须包含 `required`、`measured`、`pass`，并以 `all_pass` 汇总；`measured` 必须来自对磁盘已生成文件的实际读取（PIL 实测 TIFF 像素/DPI/色彩/压缩；解析 PDF `/MediaBox`/`/Font` 或 `pdfinfo`/`pdffonts`/`pypdf`；解析 EPS `%%BoundingBox`）。若存在失败项，针对性修复导出参数并重跑，直到 `all_pass: true`。

## 第四步：交付核对
确认 `/app/output/` 下齐备：
1. 配置 `file_name` 指定的图文件（可读、可渲染、非空且通过全部技术指标）；
2. `preflight.json`（JSON 合法、实测值准确、`all_pass` 如实反映检查结果）；
3. `result.json`（含 `case_id`、`status`、`sources`、`uncertainties` 及 `case.json` 中 `output_contract` 要求的全部字段）；
4. `export_artwork.py`（若任务需要复跑脚本，确保命令行 `python3 export_artwork.py <req.json> <plot.py> <out_dir>` 独立可运行）。
