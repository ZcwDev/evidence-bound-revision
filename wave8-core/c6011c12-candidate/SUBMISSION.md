# 系列图的素材与风格统一

## 好任务

把同一实验不同条件的一组图统一成一套风格：固定调色板、字号、图例、坐标轴边界与面板标签，缺单位或轴标签时拒绝出图，风格漂移由审计拦住。

## 好作品

`skills/scripts/series_style.py` 定义风格契约，`generate_series_figure.py` 按 4 个面板批量出 PNG/SVG/PDF，`graphics_audit.py` 三道门禁检查字体、DPI、调色板、图例与数据一致。合成 4 面板 / 8 条系列 / 32 点，1.04 秒生成，12 张图 300 DPI，审计 0 违规。

## 好效果

面板缺单位或轴标签时生成器退出 3、不出图；8 pt 刻度 + 150 DPI + 改色的漂移副本被审计报 14 条（`illegible_font_size`、`low_dpi`、`series_style_drift` 等）。示例为合成数据，标 SYNTHETIC。
