# 荧光显微组图与比例尺

## 好任务

把多通道荧光原始帧拼成可投稿的多面板组图：统一 LUT 与线性对比度、按物理像素换算比例尺、给局部放大 inset 重标定，并在缺帧或缺 `um_per_px` 时拒绝出图。

## 好作品

`skills/scripts/generate_microscopy_figure.py` 读 `case.json` 与 `.npy` 帧，输出可编辑 SVG 与 300 DPI PNG、`result.json`，再由原 `microscopy_audit.py` 三道门禁复算比例尺、面板与哈希。合成 2×4 组图 1.34 秒生成，审计 0 错。

## 好效果

缺一个面板或 `um_per_px` 时退出 2、只写 `result.json`，不产出图件；同输入重跑产物逐字节相同。当前输入为合成帧，图内标 SYNTHETIC，不代表真实实验结论。
