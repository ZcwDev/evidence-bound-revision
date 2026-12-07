# 科研协作插件：课题组多人协作交接与核验（Research-Group Collaboration Plugin）

本插件面向 DeepSeek Harness（DSH）科研协作插件赛题（`challenge-8dcf809c`），针对课题组多人配合中的核心断点（双人文献独立筛选分歧裁决、论文配图与原始切片溯源批注、实验协议/数据版本交接与行动项追责），提供确定性、离线可复测的协作引擎 `scripts/collab_plugin.py` 与交付审计器 `scripts/collab_audit.py`。

## 1. 实测 DSH 版本与环境依赖

- **实测 DSH 版本**：DeepSeek Harness `0.2.1-rc.3`（遵循 [DSH 官方开发指南](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/user/develop/basic/index.zh.md)；离线/无凭据环境下通过本地文件系统 Skill 注册与 Python 确定性内核完成全流程验证）。
- **运行依赖**：Python `3.9+` 标准库（零第三方依赖，无需网络即可跑通全部核心协作与审计命令）。
- **外部服务鉴权边界**：飞书、Slack、GitHub、Notion 与课题组共享 NAS 均作为可选同步目标，凭据仅通过环境变量读取（见 `plugin-manifest.json` 的 `auth_boundary`）；离线或缺少凭据时诚实降级为 `offline_file_handoff` / `blocked_missing_credential`，绝不硬编码密钥或伪造同步成功。

## 2. 目录结构与安装调用

```text
.
├── SKILL.md                   # DSH Skill 定义与多人协作执行规范
├── plugin-manifest.json       # 插件契约、协作模式、工具 Schema 与外部鉴权边界
├── README.md                  # 本使用说明
├── references/
│   └── scorecard.md           # 官方 100 分评分校准、零分红线与审计错误码表
├── scripts/
│   ├── collab_plugin.py       # 确定性协作引擎（init-handoff / merge-reviews / adjudicate / sync-plan / demo）
│   └── collab_audit.py        # 确定性交付审计 CLI（audit-plugin / audit-handoff / audit-result）
└── example/
    └── README.md              # 离线合成样例复测指南与真实合作者材料替换清单
```

### 安装方式

将本目录整体放入 DSH Skill 目录（如 `.dsh/skills/research-group-collab-plugin/` 或容器内 `/skills/weekly-skill/`），保持目录结构不变。在 DSH 中调用 `/research-group-collab-plugin`，或直接通过命令行运行下方工具。

## 3. 成员之间的材料交接流程

本插件采用**版本化文件交接为主、外部服务同步计划为辅**的协作方式，保证换一份新材料或二次修订仍能复跑：

1. **成员 A 发起交接包（`revision = 1`）**：执行 `init-handoff`，将待筛选文献列表或待核对配图清单打包为 `handoff.json`，记录发起人 `owner`、证据等级 `evidence_level` 与可选输入文件 SHA-256。
2. **成员 A / B 独立处理并汇总（`revision = 2`）**：两位或多位合作者分别输出评审/批注 JSON（如 `review_a.json`、`review_b.json`），执行 `merge-reviews` 按条目 ID 合并。插件保证条目 100% 守恒，自动计算一致率与 Cohen's kappa，并仅将意见不一致或标记需讨论的条目抽出至 `conflicts[]`（保留摘要、双方理由、原图路径与裁剪框）。
3. **共识裁决与修订追踪（`revision = 3`）**：双方对照 `conflicts[]` 讨论后将终审决定与理由写入 `decisions.json`，执行 `adjudicate` 生成 `adjudicated.json`，保留完整 `revision_history` 与贡献者归属。
4. **跨设备同步计划（可选）**：执行 `sync-plan --target feishu|slack|github|notion|shared_nas` 生成同步计划；若当前离线或缺少环境变量，输出 `blocked_missing_credential` 并给出基于文件与 SHA-256 的离线交接指引。

## 4. 使用样例跑通任务与结果核对

以下命令可在任意工作目录（例如 `/tmp`）运行，使用内置离线合成样例（显式标记 `evidence_level: "synthetic_demo"`）：

```bash
# 1. 生成并跑通端到端合成协作样例（双人文献筛选 -> 合并分歧 -> 裁决 -> 离线同步计划）
python3 /skills/weekly-skill/scripts/collab_plugin.py demo --out-dir /tmp/collab-demo

# 2. 审计插件包卫生、manifest 完整性、密钥泄露与离线同步诚实性
python3 /skills/weekly-skill/scripts/collab_audit.py audit-plugin \
  --root /skills/weekly-skill --output /tmp/plugin-audit.json

# 3. 审计交接产物条目守恒、版本号单调性与分歧裁决完整性
python3 /skills/weekly-skill/scripts/collab_audit.py audit-handoff \
  --artifact /tmp/collab-demo/adjudicated.json \
  --inputs /tmp/collab-demo/handoff.json \
  --output /tmp/handoff-audit.json

# 4. 审计最终结果摘要（兼容任务原生 output_contract，默认非阻塞 exit 0；加 --strict 遇错返回 1）
python3 /skills/weekly-skill/scripts/collab_audit.py audit-result \
  --result /tmp/collab-demo/demo_result.json \
  --root /skills/weekly-skill \
  --output /tmp/result-audit.json
```

### 到哪里核对结果

- `/tmp/collab-demo/merged.json`：核对 `metrics.agreement_rate`、`metrics.cohens_kappa`、`conflicts[]`（应仅暴露分歧条目 `P003`）及 `conservation.preserved == true`。
- `/tmp/collab-demo/adjudicated.json`：核对 `revision == 3`、`resolved_conflicts`、`unresolved_conflicts == []` 与 `contributors`。
- `/tmp/collab-demo/sync_plan.json`：核对离线/无凭据时 `synced == false`、`fallback_mode == "offline_file_handoff"`。
- `/tmp/plugin-audit.json`、`/tmp/handoff-audit.json`、`/tmp/result-audit.json`：核对 `ok == true`、`errors == []`，且合成样例的 `rubric_assessment.real_usage_and_benefit == 0`。

## 5. 复用说明与改进

- 本插件为针对 `challenge-8dcf809c` 全新编写的独立作品，未直接复制第三方闭源插件代码；协作场景设计参考了题目给出的两类典型科研痛点（城市绿地系统综述双人筛选与 PERIKLES/OMERO.figure 显微配图原图溯源）。
- **真实合作者交付提醒**：提交正式参赛作品前，请邀请至少一位真实合作者使用本插件完成一次实际科研任务，并将脱敏批注、修订记录或共同产物按 `example/README.md` 说明随包交付。
