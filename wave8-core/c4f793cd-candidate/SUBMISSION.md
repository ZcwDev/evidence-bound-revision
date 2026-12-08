# 生物实验样本计数与误差线

## 好任务

从原始计数表画个体点、组均值、SD 与 95% CI，并把技术孔先平均成生物学重复再算 n；组内 n<2 或缺失过多时拒绝画误差线。

## 好作品

`skills/scripts/generate_count_figure.py` 读 CSV 与 `case.json`，输出可编辑 SVG、PDF、300 DPI PNG 与 `result.json`；`bio_plot_audit.py` 核对统计量、图元与契约。合成 4 组数据 0.9 秒出图，审计 0 错。

## 好效果

某组只有 1 个生物学重复时退出 3、不出图并报 `INSUFFICIENT_BIOLOGICAL_REPLICATES`；同输入重跑逐字节相同。示例为合成数据，图内标 SYNTHETIC。
