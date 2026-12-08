# 期刊科研图导出与核对

## 好任务

针对已完成分析和作图、需要按期刊技术要求交付图稿的场景。输入是期刊技术配置和能返回 Matplotlib Figure 的 `make_figure()` 源脚本，输出指定名称的 TIFF、PDF 或 EPS 和文件实测报告。交付前发现尺寸、颜色或字体问题可减少返工。

## 好作品

从 `SKILL.md` 读取契约，按 `scripts/export_artwork.py <要求.json> <作图脚本.py> <输出目录>` 调用。导出后重新解码 TIFF 或解释矢量页，实测尺寸、颜色、字体、线宽等可检查项目。检查项在 `preflight.json` 记下要求值、实测值、通过状态与方法。调用和环境见 [README](README.md)。

## 好效果

本地用两套独立绘图输入复验，包含 CMYK/LZW TIFF、透明 TIFF、保留原生图元与字体的 PDF，以及经 Ghostscript 实际解释的 EPS。不可支持的要求和实测失败会留在报告。未覆盖官方隐藏样例，也未验证任何外部排版软件兼容性。
