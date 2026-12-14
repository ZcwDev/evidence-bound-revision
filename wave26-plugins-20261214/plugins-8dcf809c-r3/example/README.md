# 离线合成样例与真实合作者交付指南（Example & Reproducibility Guide）

> **诚实声明**：本目录及 `collab_plugin.py demo` 产生的样例全部属于 `evidence_level: "synthetic_demo"`（合成演示数据），仅用于验证插件离线可运行性与审计门禁，**不构成真实合作者使用证据**。按赛题规则，若未替换为真实合作者的脱敏协作产物，「真实使用与科研收益（40 分）」应如实计 `0` 分。

## 1. 一键复测离线合成样例（双人文献筛选场景）

在任意工作目录（如 `/tmp`）运行：

```bash
python3 /skills/weekly-skill/scripts/collab_plugin.py demo --out-dir /tmp/collab-demo
```

该命令将自动生成并执行完整闭环：
1. `items.json`：3 篇城市绿地与疫情出行主题合成文献（`P001`–`P003`）。
2. `handoff.json`（`revision = 1`）：由 `researcher_a` 发起交接包，附输入文件 SHA-256。
3. `review_a.json` / `review_b.json` -> `merged.json`（`revision = 2`）：两位研究者独立筛选后合并，`P001`（include）与 `P002`（exclude）达成一致，`P003` 因「近郊森林公园是否纳入城市绿地」产生分歧并自动抽入 `conflicts[]`（一致率 `0.6667`，Cohen's kappa `0.4`）。
4. `decisions.json` -> `adjudicated.json`（`revision = 3`）：记录共识裁决与行动责任人，保持 3/3 条目守恒。
5. `sync_plan.json`：检测 `FEISHU_WEBHOOK_URL` / `FEISHU_APP_TOKEN` 缺失后诚实降级为 `blocked_missing_credential` + `offline_file_handoff`（`synced: false`）。
6. `demo_result.json`：显式标记 `evidence_level: "synthetic_demo"` 与 `rubric_assessment.real_usage_and_benefit: 0`。

## 2. 第二典型场景：论文配图与原图裁剪溯源核对

对于显微图像/实验配图审稿交接（如核对「图 2B」对应的原始切片及裁剪框），可准备如下条目 JSON 并复用同一套命令：

```json
[
  {
    "id": "Fig2B",
    "panel": "Figure 2B - Treated cortex ROI",
    "raw_image": "/input/raw_slides/slide_04_ch2.txt",
    "crop_box": {"x": 120, "y": 80, "width": 512, "height": 512}
  }
]
```

依次执行 `init-handoff --workflow figure_provenance_review`、`merge-reviews`（汇总制图者与审稿合作者的批注）与 `adjudicate`（记录修改结果与新版本号），随后运行 `collab_audit.py audit-handoff` 校验条目守恒与版本号递增。

## 3. 替换为真实合作者产物的交付清单

提交最终 ZIP 压缩包参加路演前，请补充真实协作记录并确保：
- 至少一位实际合作者独立运行或提交其负责环节的脱敏批注/评审 JSON；
- 将 `evidence_level` 更新为 `real_collaborator` 并附上可核对的共同产物与前后对比（计入整理、核对与维护成本后的净收益说明）；
- 运行 `collab_audit.py audit-plugin --strict`、`audit-handoff --strict` 与 `audit-result --strict` 确认零硬错误。
