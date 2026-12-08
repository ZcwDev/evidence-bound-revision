# 电池充放电与循环性能作图

## 好任务

从原始 cycler 表画三联图：GCD 充放电分支、双 y 轴循环容量与库仑效率、倍率阶梯与恢复率；CE>100% 照原值画并加注，缺电压窗口或 CE 列时拒绝出图。

## 好作品

`skills/scripts/generate_battery_figure.py` 读 case 与三张 cycler CSV，重算 CE 与保持率，输出可编辑 SVG、300 DPI PNG 与 `result.json`；`battery_plot_audit.py` 三道门禁复核。合成 99 圈数据 0.9 秒出图，PNG 4800×1890 / 300 DPI，审计 0 错。

## 好效果

缺电压窗口或 CE 数据时退出 3，删除旧图、只写 `result.json`；缺失循环断线不补。示例为合成数据，标 SYNTHETIC。
