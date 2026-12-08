# 曲线图片的数据恢复与可编辑重绘

## 好任务

从科研曲线图片恢复 (x, y) 数据：逐面板标定线性/log10 轴，按颜色分离曲线，给出逐点不确定度，遮挡段标 `occluded` 而不是补 0，再重绘可编辑 SVG 与 300 DPI PNG。

## 好作品

`skills/scripts/generate_digitized_curve.py` 读图片与 `case.json` 标定，输出 CSV、校准 JSON、重绘 SVG/PNG 与 `result.json`；`digitize_audit.py` 三道门禁复核标定残差、恢复点与遮挡。合成双面板 933 点，标定残差 <1 px，对真值 RMS 0.397%。

## 好效果

只有 1 个刻度、全白图、刻度失配或曲线像素不足时退出 2，只写 `result.json`；遮挡段在 CSV/SVG/PNG 全部断开，不插值。示例为合成图，标 SYNTHETIC。
