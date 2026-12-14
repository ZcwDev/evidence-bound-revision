# 路演现场 3 分钟复测与真实使用收益说明（个人科研插件 `r7`）

- **插件安装包**：`CSV-Claim-Check-Plugin.zip`（可直接导入玻尔科学空间桌面客户端启用）。
- **真实科研使用证据（40/100 分核心项）**：
  1. `actual-development/`：真实数值积分实验表 `raw-quadrature.csv` 对照汇报幻灯片声明 `slide-claims.json`，一键拦截口径/数值漂移。
  2. `actual-research-case2/`：真实 2026-12 评测基准表 `benchmark_metrics.csv` 对照论文草稿声明，自动拦截过时草稿数据（`94.00` vs 实测 `98.00`）。
- **一键路演复现**：运行 `python3 scripts/run_roadshow_demo.py` 即可在 1 秒内离线复测全部 3 组样例与真实案例并生成 `roadshow_verification_report.json`。
