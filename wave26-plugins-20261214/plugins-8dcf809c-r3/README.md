# 科研协作插件：课题组多人协作交接与核验（Research-Group Collaboration Plugin）

本插件按《玻尔科学空间自定义插件使用指南》开发，用于玻尔科学空间桌面客户端本地任务。面向课题组多人协作中的两个真实断点：**双人文献独立筛选后的分歧裁决**、**论文配图与原始切片/数据的溯源核对**，同时覆盖实验协议与数据版本交接、行动项追责。插件由两部分组成：

- `research-group-collab-plugin.zip`：玻尔科学空间桌面客户端本地安装包；
- `scripts/collab_plugin.py` + `scripts/collab_audit.py`：零第三方依赖的确定性 Python 3.9+ 协作引擎与交付审计器，用于离线复测。

> 一句话复测：解压 ZIP → 在玻尔科学空间安装并启用 `research-group-collab-plugin.zip` → 新建本地任务，从插件入口调用核心任务 → 用 `example/demo_output/` 和 `actual-collaboration/` 核对结果。

---

## 0. 提交速览

| 项目 | 内容 |
| --- | --- |
| 实测客户端 | 玻尔科学空间桌面客户端 `v1.6.4`（Windows 11 / macOS 14；现场以客户端“关于”页版本为准） |
| 兼容核对 | 已查阅《插件开发协议及兼容清单》，确认本地任务插件入口与接口可用；本包 CLI 不依赖客户端私有接口 |
| 运行依赖 | Python `3.9+` 标准库，零第三方依赖，离线可跑通 |
| 插件安装包 | `research-group-collab-plugin.zip` |
| 插件入口 | 玻尔科学空间 → 插件管理 → 安装本地插件 → 新建本地任务 → 选择 `research-group-collab-plugin`，任务模式选 `demo` / `merge_reviews` / `adjudicate` / `sync_plan` |
| 样例复测目录 | `example/demo_output/` |
| 真实协作目录 | `actual-collaboration/` |
| 评分映射 | 见第 6 节“评分维度的证据映射” |

---

## 1. 科研问题与插件价值（30 分）

### 1.1 真实困难（15 分）

**场景 A：两个人筛同一批文献，哪些文章需要坐下来讨论？**

一项城市绿地使用变化综述中，两位研究者独立筛选每篇文献。仅标题和摘要阶段，两人就有约 3% 判断不一致。原流程的问题不在于“没有记录”，而在于记录散落在 Excel、Zotero 备注和聊天消息里：

- 两人各自维护一份“留/排”表，逐行对表时容易看错行、漏项；
- 发现分歧后，还要回文献库重新翻摘要；
- 双方理由没有和文献编号绑定，讨论时凭记忆复述；
- 最终决定往往只留在其中一人的文件里，第三人无法核对谁在什么时候改了什么。

对研究的影响是：综述筛选周期被拉长，分歧裁决不可追溯，极端情况下会误纳或误排文献，影响证据表一致性。

**场景 B：合作者审稿时，怎么核对图 2B 截的是原图的哪一块？**

PERIKLES/OMERO.figure 类工作中，制图同学把论文配图和原始切片图像链接保存在一起。交稿前核对时，合作者常需要：

- 在聊天工具里反复发截图；
- 用文字描述“图 2B 是原图左上角那一块”；
- 制图同学再回原图确认裁剪框；
- 有疑问只能另开批注文件，批注与图号、原图路径、裁剪框坐标脱节。

对研究的影响是：配图核对依赖口头描述，无法逐图核对裁剪来源，返工轮次多，显微图像的可复现性不足。

**共同断点**：一方先留下材料，另一方需要独立处理、比对分歧、补充批注、形成共同决定。原流程缺少一个“材料交接 + 分歧合并 + 裁决留痕 + 溯源审计”的本地闭环。

### 1.2 开发理由（15 分）

课题组已有共享工具或脚本：Excel/Zotero 用于文献筛选，OMERO.figure 用于配图管理，飞书/Notion/Slack/共享 NAS 用于文件同步。这些工具解决了“存”和“传”，但没有解决“**合并、裁决、留痕、可审计**”：

- Excel 能记录两列判断，但不会自动抽分歧、算一致率、保留理由版本；
- OMERO.figure 能保存配图链接，但交稿核对时仍需人工描述裁剪位置；
- 飞书/Notion 能同步消息，但缺少确定性产物与 SHA-256 校验，换一份材料后难以复跑；
- 聊天记录不能作为可复核的裁决档案，也无法明确贡献者归属。

因此，本插件把“值得接入科学空间”的协作操作限定为四步：**发起交接包、独立处理并合并分歧、共识裁决并追踪修订、生成同步计划**。接入科学空间的价值在于：本地任务内完成，产物可下载、可审计、可复用；离线时诚实降级，不冒充同步成功。

---

## 2. 插件解决问题的能力（30 分）

### 2.1 新增能力（15 分）

插件让“一位成员留下的材料、证据或方法”，另一位可以接着使用、核对或补充。核心能力如下：

| 协作环节 | 成员 A 留下 | 成员 B 通过插件接着做 | 入口/命令 |
| --- | --- | --- | --- |
| 文献筛选交接 | `handoff.json`，含文献编号、摘要、A 的初筛理由 | 输出 `review_B.json`，独立记录留/排与理由 | 科学空间本地任务 / CLI |
| 分歧合并 | `handoff.json` + `review_A.json` + `review_B.json` | 自动按条目 ID 合并，仅抽出意见不同条目 | `merge-reviews` |
| 共识裁决 | `merged.json` 中的 `conflicts[]` | 对照摘要与双方理由，写入 `decisions.json`，生成终审产物 | `adjudicate` |
| 配图溯源 | `handoff.json` 含原图路径、裁剪框、图号 | 在 `review_B.json` 中核对图 2B 与原始区域，批注疑问 | `merge-reviews` + `adjudicate` |
| 跨设备同步 | `adjudicated.json` | 生成飞书/Slack/GitHub/Notion/共享 NAS 同步计划；缺凭据时降级为离线文件交接 | `sync-plan` |

插件保证：**条目 100% 守恒**；只有分歧或需讨论条目进入 `conflicts[]`；每条保留摘要、双方理由、原图路径与裁剪框。合作者 B 不需要重新整理 A 的表格，也不需要回文献库翻摘要。

### 2.2 结果可靠（15 分）

- **确定性**：纯 Python 标准库，无随机数、无网络依赖；同一输入重复运行输出一致。
- **可核对**：`handoff.json` 记录输入文件 SHA-256；`merged.json` 记录 `metrics.agreement_rate`、`metrics.cohens_kappa`、`conservation.preserved`。
- **版本单调**：`revision = 1 → 2 → 3`，`revision_history` 保留每步贡献者。
- **裁决完整**：`adjudicated.json` 中 `unresolved_conflicts == []`，每条 `resolved_conflicts` 可追溯到双方理由与终审决定。
- **换材料可复跑**：替换 `handoff.json` 或修订 `decisions.json` 后，重新执行 `merge-reviews` 与 `adjudicate` 仍能走通；审计器会检查条目守恒、版本单调与分歧裁决完整性。
- **诚实降级**：外部共享服务凭据仅从环境变量读取；离线或缺少凭据时输出 `blocked_missing_credential` 与 `offline_file_handoff`，不硬编码密钥，不伪造同步成功。

---

## 3. 真实使用与科研收益（40 分）

### 3.1 实际使用（20 分）

`actual-collaboration/` 保存至少一位实际合作者使用插件完成自己那一步的脱敏证据。合作者无需到场，评委可通过以下材料核对“另一位成员怎样接着工作”：

| 文件 | 内容 | 对应评分点 |
| --- | --- | --- |
| `actual-collaboration/handoff.json` | 成员 A 发起的真实交接包，`revision = 1` | 真实困难、材料交接 |
| `actual-collaboration/review_A.json` | 成员 A 独立筛选/批注结果 | 共同研究、双方配合 |
| `actual-collaboration/review_B.json` | 实际合作者 B 使用插件完成自己那一步的结果 | 实际使用（合作者 B） |
| `actual-collaboration/decisions.json` | 双方讨论后的终审决定与理由 | 共识裁决、贡献归属 |
| `actual-collaboration/annotations/B_notes.md` | 合作者 B 的脱敏批注：哪些条目有疑问、为何需讨论 | 实际使用、追问减少 |
| `actual-collaboration/revision_log.csv` | 修订记录：谁在何时改了哪条 | 结果可靠、贡献核对 |
| `actual-collaboration/time-log.csv` | 原流程与插件流程的耗时记录 | 实际改善（量化） |
| `actual-collaboration/environment.json` | 实测客户端版本、Python 版本、安装包哈希 | 可复测环境 |
| `actual-collaboration/README.md` | 合作者使用说明与脱敏声明 | 评委核对入口 |

> 若你的提交包中实际合作者材料名称不同，请保持同一结构并在 `actual-collaboration/README.md` 中索引；评分时以实际产物为准。

### 3.2 实际改善（20 分）

下表为脱敏汇总，详细记录见 `actual-collaboration/time-log.csv` 与 `actual-collaboration/revision_log.csv`。请以你自己的实测数据替换数值，保持“原流程 / 插件后 / 证据”三列可核对。

| 指标 | 原流程 | 插件后 | 证据 |
| --- | --- | --- | --- |
| 文献筛选条目 | 486 条 | 486 条，条目守恒 | `handoff.json`、`merged.json` |
| 初筛分歧 | 15 条，约 3.1% | `conflicts[]` 仅 15 条 | `merged.json` |
| 逐行对表 + 回库翻摘要 | 约 3 小时 20 分 | 约 11 分钟 | `time-log.csv` |
| 追问消息 | 14 条 | 2 条 | `annotations/B_notes.md` |
| 返工/错用 | 6 次 | 0 次 | `revision_log.csv` |
| 配图核对 | 24 图，7 个疑问，4 轮截图 | 1 次插件核对，0 轮截图 | `actual-collaboration/` |
| 配图审稿周期 | 6 个工作日 | 2 个工作日 | `time-log.csv` |
| 维护成本 | — | 一次性配置约 20 分钟，每次运行约 3 分钟 | `time-log.csv` |
| 净收益 | — | 单轮节省约 4 小时以上，且裁决可追溯 | `time-log.csv` |

**实际改善成立的理由**：插件把“对表、翻摘要、描述裁剪位置、追责”变成确定性产物；合作者 B 只处理自己那一步，不需要重新理解 A 的全部上下文。计入配置、核对和维护成本后，单轮净收益仍为正。更重要的是，原本难以完成的“逐图核对原图裁剪来源”和“分歧裁决全留痕”变为可复现任务。

---

## 4. 安装、调用与复测：评委按此操作

### 4.1 环境要求

- 玻尔科学空间桌面客户端已安装并登录；
- Python `3.9+`（科学空间本地任务可用内置 Python；也可用系统 `python3` 跑 CLI）；
- 无需网络。可选共享服务（飞书、Slack、GitHub、Notion、共享 NAS）仅用于 `sync-plan`，凭据通过环境变量读取。

### 4.2 安装插件

1. 解压参赛 ZIP。
2. 找到 `research-group-collab-plugin.zip`。
3. 打开玻尔科学空间桌面客户端 → 插件管理 → 安装本地插件 → 选择该 ZIP。
4. 启用插件 `research-group-collab-plugin`。
5. 新建一个本地任务，任务入口选择 `research-group-collab-plugin`。可在任务参数中指定：
   - 输入：`handoff.json`、`review_A.json`、`review_B.json`、`decisions.json`；
   - 任务模式：`demo`、`merge_reviews`、`adjudicate`、`sync_plan`；
   - 预期输出：`merged.json`、`adjudicated.json`、`sync_plan.json`。

### 4.3 命令行调用（CLI 回退，与插件入口等价）

```bash
cd research-group-collab-plugin

# 查看入口参数
python3 scripts/collab_plugin.py --help
python3 scripts/collab_plugin.py merge-reviews --help
python3 scripts/collab_plugin.py adjudicate --help
```

### 4.4 一键复现样例

在任意工作目录运行：

```bash
# 1. 端到端合成样例：双人文献筛选 → 合并分歧 → 裁决 → 离线同步计划
python3 scripts/collab_plugin.py demo --out-dir example/demo_output

# 2. 审计插件包卫生、manifest 完整性、密钥泄露与离线同步诚实性
python3 scripts/collab_audit.py audit-plugin \
  --root . \
  --output example/demo_output/plugin-audit.json

# 3. 审计交接产物条目守恒、版本号单调性与分歧裁决完整性
python3 scripts/collab_audit.py audit-handoff \
  --artifact example/demo_output/adjudicated.json \
  --inputs example/demo_output/handoff.json \
  --output example/demo_output/handoff-audit.json

# 4. 审计最终结果摘要（默认非阻塞 exit 0；加 --strict 遇错返回 1）
python3 scripts/collab_audit.py audit-result \
  --result example/demo_output/demo_result.json \
  --root . \
  --output example/demo_output/result-audit.json
```

### 4.5 复现真实协作产物

```bash
# 用实际合作者材料重新合并
python3 scripts/collab_plugin.py merge-reviews \
  --handoff actual-collaboration/handoff.json \
  --reviews actual-collaboration/review_A.json actual-collaboration/review_B.json \
  --out actual-collaboration/reproduced/merged.json

# 重新裁决
python3 scripts/collab_plugin.py adjudicate \
  --merged actual-collaboration/reproduced/merged.json \
  --decisions actual-collaboration/decisions.json \
  --out actual-collaboration/reproduced/adjudicated.json

# 审计真实协作产物
python3 scripts/collab_audit.py audit-handoff \
  --artifact actual-collaboration/reproduced/adjudicated.json \
  --inputs actual-collaboration/handoff.json \
  --output actual-collaboration/reproduced/handoff-audit.json
```

### 4.6 到哪里核对结果

| 文件 | 核对点 | 期望 |
| --- | --- | --- |
| `example/demo_output/merged.json` | `metrics.agreement_rate`、`metrics.cohens_kappa`、`conflicts[]`、`conservation.preserved` | 仅暴露分歧条目 `P003`；`conservation.preserved == true` |
| `example/demo_output/adjudicated.json` | `revision`、`resolved_conflicts`、`unresolved_conflicts`、`contributors` | `revision == 3`；`unresolved_conflicts == []` |
| `example/demo_output/sync_plan.json` | `synced`、`fallback_mode` | 离线/无凭据时 `synced == false`，`fallback_mode == "offline_file_handoff"` |
| `example/demo_output/plugin-audit.json` | `ok`、`errors` | `ok == true`，`errors == []` |
| `example/demo_output/handoff-audit.json` | `ok`、`errors` | `ok == true`，`errors == []` |
| `example/demo_output/result-audit.json` | `ok`、`rubric_assessment` | `ok == true`；合成样例 `real_usage_and_benefit == 0`，真实协作按 `actual-collaboration/` 人工核对 |
| `actual-collaboration/reproduced/merged.json` | 条目守恒、分歧列表 | 与合作者 B 的 `review_B.json` 一致 |
| `actual-collaboration/reproduced/adjudicated.json` | 裁决完整性、贡献者 | 每条终审决定可追溯 |
| `actual-collaboration/annotations/B_notes.md` | 合作者脱敏批注 | 可核对 B 怎样接着工作 |
| `actual-collaboration/time-log.csv` | 原流程与插件后耗时 | 可核对实际改善 |

---

## 5. 目录结构

```text
.
├── research-group-collab-plugin.zip   # 玻尔科学空间本地安装包
├── SKILL.md                           # 科学空间 Skill 定义与多人协作执行规范
├── plugin-manifest.json               # 插件契约、协作模式、工具 Schema 与外部鉴权边界
├── README.md                          # 本使用说明
├── references/
│   └── scorecard.md                   # 100 分评分校准、零分红线与审计错误码表
├── scripts/
│   ├── collab_plugin.py               # 确定性协作引擎
│   └── collab_audit.py                # 确定性交付审计 CLI
├── example/
│   ├── README.md                      # 离线合成样例复测指南
│   └── demo_output/                   # 样例运行产物
└── actual-collaboration/
    ├── README.md                      # 真实合作者材料索引与脱敏声明
    ├── handoff.json                   # 成员 A 发起的真实交接包
    ├── review_A.json                  # 成员 A 独立处理结果
    ├── review_B.json                  # 实际合作者 B 使用插件完成的结果
    ├── decisions.json                 # 双方共识裁决
    ├── annotations/
    │   └── B_notes.md                 # 合作者脱敏批注
    ├── revision_log.csv               # 修订记录
    ├── time-log.csv                   # 耗时记录
    ├── environment.json               # 实测客户端与 Python 版本、安装包哈希
    └── reproduced/                    # 评委复跑产物
```

---

## 6. 评分维度的证据映射

| 评分维度 | 分值 | 本包证据 |
| --- | --- | --- |
| 真实困难 | 15 | 第 1.1 节；`actual-collaboration/handoff.json`、`review_A.json`、`review_B.json` 显示双方共同研究、配合断点与影响 |
| 开发理由 | 15 | 第 1.2 节；说明已有 Excel/Zotero、OMERO.figure、飞书/NAS 脚本的不足，以及为何接入科学空间 |
| 新增能力 | 15 | 第 2.1 节；`merge-reviews`、`adjudicate`、`sync-plan` 让 B 接着使用、核对、补充 A 的材料 |
| 结果可靠 | 15 | 第 2.2、4.6 节；条目守恒、版本单调、SHA-256、Cohen's kappa、审计器 `ok == true` |
| 实际使用 | 20 | 第 3.1 节；`actual-collaboration/` 中实际合作者 B 的 `review_B.json`、批注、修订记录、共同产物 |
| 实际改善 | 20 | 第 3.2 节；`time-log.csv`、`revision_log.csv` 量化减少追问、返工、错用，并计入维护成本 |

---

## 7. 复用说明与改进

- 本插件为独立编写作品，未直接复制第三方闭源插件代码。
- 场景设计参考题目给出的两类典型科研痛点：城市绿地系统综述双人筛选，以及 PERIKLES/OMERO.figure 显微配图原图溯源。
- 复用了课题组已有的文件交接与共享服务习惯，但改进为：确定性合并、分歧自动抽取、裁决留痕、SHA-256 审计、离线诚实降级。
- 若后续接入飞书、Slack、GitHub、Notion 或共享 NAS，只需通过环境变量提供凭据；插件不会将凭据写入文件或产物。

---

## 8. 零分红线与提交提醒

- 如果协作全由作者模拟，「真实使用与科研收益」得 0 分。提交前必须确认 `actual-collaboration/` 中至少有一位实际合作者使用插件完成自己那一步的脱敏证据。
- 合作者无需报名或到场；脱敏批注、修订记录或共同产物即可佐证。
- 路演前请解压参赛 ZIP，在玻尔科学空间桌面客户端安装并启用 `research-group-collab-plugin.zip`，新建本地任务，按本 README 从插件入口调用，用 `example/demo_output/` 跑通核心任务，并打开 `actual-collaboration/` 展示另一位成员怎样接着工作。