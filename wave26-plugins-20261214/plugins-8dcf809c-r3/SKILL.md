---
name: research-group-collab-plugin
description: Design, implement, and verify DeepSeek Harness (DSH) plugins that improve multi-member research-group collaboration workflows with deterministic handoff, review routing, offline degradation, and honest rubric-aligned auditing.
---

# 科研协作插件工程与交付核验（Research-Group Collaboration Plugin）

面向课题组真实多人配合场景，以原始协作材料、可运行插件代码与可核对的成员产物为唯一事实依据，构建离线可复测的 DeepSeek Harness（DSH）协作插件，绝不伪造外部服务同步、API 凭据或合作者使用记录。

## 1. 协作瓶颈诊断与插件接口设计（真实困难 + 开发理由）

1. **锁定具体多人配合断点**：从原始材料出发，明确成员分工、交接断点与研究损失，优先覆盖高频科研协作痛点：
   - **双人文献筛选与分歧裁决**：按文献 ID 合并独立筛选表，仅暴露分歧条目并列展示摘要与双方理由，记录终审共识。
   - **配图/原图溯源与稿件审稿路由**：将论文子图与共享原图路径、裁剪坐标及审稿批注绑定，消除来回截图与位置描述成本。
   - **协议/数据交接、实验日志版本追踪与组会行动项追责**：显式记录责任人、输入产物哈希、修订版本号与可复现环境清单。
2. **论证接入 DSH 的增量价值**：对照课题组原有共享表格、即时通讯或零散脚本，说明哪一步协作操作值得接入 DSH（Skill/Agent/工作台），并根据实际条件选择**文件交接**或**共享服务接入**。
3. **模块化离线可测契约**：在 `plugin-manifest.json` 声明插件名称、版本、工具输入/输出 JSON Schema、协作模式与外部鉴权边界（仅引用环境变量占位符，严禁硬编码密钥或 Token）。

## 2. 确定性协作引擎：交接、合并、裁决与降级

使用标准库引擎 `/skills/weekly-skill/scripts/collab_plugin.py` 跑通多人协作闭环，保证条目 100% 守恒、贡献者归属清晰且修订可复跑：

```bash
# 1. 初始化带贡献者归属与可选文件 SHA-256 的协作交接包
python3 /skills/weekly-skill/scripts/collab_plugin.py init-handoff \
  --workflow dual_screening --owner researcher_a --items <items.json> --output <handoff.json>

# 2. 合并多位合作者的独立评审/批注（输出分歧集、一致率与 Cohen's kappa，禁止静默丢条）
python3 /skills/weekly-skill/scripts/collab_plugin.py merge-reviews \
  --handoff <handoff.json> --reviews <rev_a.json> <rev_b.json> --output <merged.json>

# 3. 写入分歧裁决或审稿修订并递增版本号（支持新材料/二次修订复跑）
python3 /skills/weekly-skill/scripts/collab_plugin.py adjudicate \
  --merged <merged.json> --decisions <decisions.json> --output <adjudicated.json>

# 4. 生成外部服务同步计划（Slack/飞书/GitHub/Notion 离线或无凭据时诚实降级为文件交接）
python3 /skills/weekly-skill/scripts/collab_plugin.py sync-plan \
  --artifact <adjudicated.json> --target feishu --output <sync-plan.json>

# 5. 运行端到端离线合成演示（显式标记 evidence_level=synthetic_demo）
python3 /skills/weekly-skill/scripts/collab_plugin.py demo --out-dir <demo_dir>
```

## 3. 确定性交付审计与诚实边界

交付前依次执行审计脚本（默认非阻塞 `exit 0` 输出 `errors`/`warnings` JSON；加 `--strict` 遇错误返回 `1`）。审计器原样尊重任务原生 `output_contract`，兼容 `/input/...`、`/app/...` 与相对路径，兼容纯字符串或对象 `sources`/`uncertainties`，仅在声明 `sha256` 时校验摘要：

```bash
python3 /skills/weekly-skill/scripts/collab_audit.py audit-plugin --root <plugin_root> --output <plugin-audit.json>
python3 /skills/weekly-skill/scripts/collab_audit.py audit-handoff --artifact <adjudicated.json> --inputs <handoff.json> --output <handoff-audit.json>
python3 /skills/weekly-skill/scripts/collab_audit.py audit-result --result <result.json> --root <plugin_root> --output <result-audit.json>
```

- **真实合作者与净收益红线**：至少需一位实际合作者的脱敏批注、修订记录或共同产物佐证；若协作全由作者模拟，必须标记 `evidence_level: "synthetic_demo"` 且「真实使用与科研收益」如实计 `0` 分；对比原流程时须计入整理、核对与维护成本。
- **鉴权与离线诚实降级**：外部服务不可达或缺少凭据时必须标为 `offline_file_handoff` 或 `blocked_missing_credential`，严禁伪造 `synced: true` 或远端 HTTP 200 响应。
- **交付三要素与包卫生**：交付包须含完整插件文件、脱敏样例与实际协作产物、`README.md`（实测 DSH 版本、依赖、安装调用、交接流程、样例复测与复用说明），且仅保留 UTF-8 纯文本文件（禁用二进制、符号链接与 `__pycache__`）。
