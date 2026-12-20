---
name: artwork-export-preflight
description: 按期刊与出版技术规范导出科研图稿（TIFF/PDF/EPS），对真实生成文件逐项实测预检并输出 preflight.json 与 result.json。当输入包含要求配置 JSON 与提供 make_figure() 的作图脚本时使用。
---

# 规范导出与文件检查（S06）

## 核心调用（必选入口）
1. 发现输入文件：读取技术要求 JSON（含 `file_name`、格式、物理尺寸 `width_mm`/`height_mm`、分辨率 `dpi`、颜色模式、压缩方式、字体、透明度、线宽、文件大小上限等）和包含 `make_figure()` 的 Python 作图脚本。
2. 直接执行确定性导出与实测预检脚本：
   ```bash
   python3 /skills/weekly-skill/export_artwork.py <要求.json> <作图脚本.py> <输出目录>
   ```
3. 核验输出目录中以下文件全部存在且有效：
   - 按 `file_name` 导出的目标图文件（TIFF / PDF / EPS）
   - `preflight.json`（每项含 `required`、`measured`、`pass`，及总览 `all_pass`）
   - `result.json`（符合平台统一约定，含 `status`、`sources`、`uncertainties`）

## 关键质量红线
- **精确物理尺寸**：当配置要求 `width_mm` / `height_mm` 时，通过 `fig.set_size_inches(w_mm/25.4, h_mm/25.4)` + `tight_layout()` 控制画布，**禁止**随意加 `bbox_inches="tight"` 导致物理尺寸漂移。
- **矢量与字体保留**：PDF/EPS 强制设置 `pdf.fonttype=42`、`ps.fonttype=42`；若配置要求禁止透明度或目标为 EPS/CMYK，必须做实底展平（白色背景 + `alpha=1.0`）。
- **线宽与字号底线**：若配置给定 `min_line_width_pt` 或 `min_font_size_pt`，在导出前统一抬升低于底线的曲线、坐标轴与标注。
- **实测预检绝不编造**：`preflight.json` 中的每一项 `measured` 必须来自对磁盘已生成文件的实际读取（PIL 读取 TIFF 的 `dpi`/`mode`/`compression`/像素尺寸换算 mm；读取 PDF `/MediaBox` 与 `/Font`；读取 EPS `%%BoundingBox`）。若 `all_pass` 为 `false`，必须针对失败项调整参数重导并重新实测，或如实输出 `status: "partial"`。
- **能力边界**：仅负责按规范导出与实测预检，不新增数据分析、不篡改科研数据、不靠仅改头信息或插值谎称恢复高分辨率，也不声称通过了未实际运行的外部软件兼容测试。
