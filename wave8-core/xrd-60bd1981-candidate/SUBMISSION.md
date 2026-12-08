# XRD 图稿自查与修复

## 好任务

对 XRD 扫描做多峰 Pseudo-Voigt 拟合、Bragg d 与 Scherrer D、两相 height/area 分数，修掉草稿里的峰内标签重叠、硬编码路径、缺 PDF stick 面板等问题，交付 600 DPI PNG 与可编辑 SVG。

## 好作品

`skills/scripts/generate_xrd_figure.py` 读扫描与参考卡，拟合并渲染主图、stick 面板、相标记与摘要 inset，同时输出 `plot_xrd_fixed.py`、`result.json` 与逐行缺陷表；`xrd_audit.py` 三道门禁复核。合成两相扫描 8 峰，R²=0.99977，PNG 5120×4002 / 600 DPI，审计 0 错。

## 好效果

噪声-only 或单峰扫描退出 3、不出图；峰位不被移到卡片位置。示例为合成扫描，标 SYNTHETIC。
