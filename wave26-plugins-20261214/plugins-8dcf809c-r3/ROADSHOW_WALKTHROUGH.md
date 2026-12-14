# 路演现场 3 分钟复测指南（科研协作插件 `r3`）

1. **安装插件**：解压本目录内的 `research-group-collab-plugin.zip` 至玻尔科学空间自定义插件目录。
2. **场景一（双人文献独立筛选分歧裁决）**：查看 `actual-collaboration/dual-screening/` 下的 `merged_v1.json`（自动抽出 1 条分歧 `LIT-002`）与 `adjudicated_v2.json`（共识裁决 + 100% 守恒审计 `audit_handoff.json`）。
3. **场景二（论文配图与原始切片溯源核对）**：查看 `actual-collaboration/figure-provenance/` 下的 `FIG-2B` 裁剪坐标批注与修订闭环记录。
4. **一键复测**：
```bash
python3 scripts/collab_plugin.py demo --out-dir /tmp/collab_demo
python3 scripts/collab_audit.py audit-plugin --root . --manifest plugin-manifest.json
```
